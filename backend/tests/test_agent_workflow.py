from datetime import timedelta
from unittest import TestCase

from decimate_api.agents.contracts import PreferenceFinding, SpecialistUnavailable
from decimate_api.agents.workflow import build_research_graph
from decimate_api.compatibility import assess_compatibility
from decimate_api.decisions import complete_research
from decimate_api.research_models import Brief, Candidate, Evidence, EvidenceField, Research, now


def observation(
    id_: str, field: EvidenceField, value: int, *, old: bool = False,
) -> Evidence:
    return Evidence(
        id=id_, field=field, value=value, verification="verified", mode="fixture",
        source_label="Compatibility test fixture",
        checked_at=now() - timedelta(days=2) if old else now(),
    )


def candidate(id_: str, *evidence: Evidence) -> Candidate:
    return Candidate(id=id_, name=id_.title(), note="", evidence=list(evidence))


class AgentWorkflowTest(TestCase):
    brief = Brief(category="television", budget_try=30_000, min_screen_inches=50, preferences=["Movies"])

    def session(self, *candidates: Candidate, confirmed: bool = True) -> Research:
        return Research(request="A TV for movies.", brief=self.brief, confirmed=confirmed, candidates=list(candidates))

    def test_unconfirmed_brief_skips_every_specialist(self) -> None:
        def unexpected(*_):
            self.fail("A specialist ran before confirmation.")

        graph = build_research_graph(specifications=unexpected, prices=unexpected, experiences=unexpected)
        report = graph.invoke({"research": self.session(confirmed=False)})["report"]
        self.assertEqual(report.status, "awaiting_confirmation")
        self.assertEqual(report.specialists, [])
        self.assertIsNone(report.advice)

    def test_conflicting_observations_are_pending_for_agent_and_saved_decisions(self) -> None:
        item = candidate(
            "conflict",
            observation("price-a", "price_try", 27_000),
            observation("price-b", "price_try", 32_000),
            observation("screen-a", "screen_inches", 55),
        )
        result = assess_compatibility(self.brief, item)
        self.assertEqual(result.status, "pending")
        self.assertEqual(result.checks[0].evidence_ids, ["price-a", "price-b"])
        state = self.session()
        complete_research(state, [item.model_copy(deep=True)])
        self.assertEqual(state.candidates[0].status, "pending")

    def test_routes_specialists_only_where_needed_and_keeps_advice_read_only(self) -> None:
        calls = []
        ready = candidate(
            "ready", observation("ready-price", "price_try", 29_000),
            observation("ready-screen", "screen_inches", 55),
        )
        missing_both = candidate("small")
        old_price = candidate(
            "old", observation("old-price", "price_try", 25_000, old=True),
            observation("old-screen", "screen_inches", 50),
        )
        already_failed = candidate("over", observation("over-price", "price_try", 33_000))

        def specifications(brief, candidates):
            calls.append(("specifications", [item.id for item in candidates]))
            self.assertEqual(brief, self.brief)
            return {"small": [observation("small-screen", "screen_inches", 43)]}

        def prices(_, candidates):
            calls.append(("prices", [item.id for item in candidates]))
            return {"old": [observation("refreshed-price", "price_try", 27_000)]}

        def experiences(_, candidates):
            calls.append(("experiences", [item.id for item in candidates]))
            return [
                PreferenceFinding(
                    id="review-1", candidate_id="ready", preference="Movies",
                    summary="Test finding for movie playback.",
                    source_url="https://example.test/review", checked_at=now(),
                ),
            ]

        research = self.session(ready, missing_both, old_price, already_failed)
        before = research.model_dump()
        graph = build_research_graph(specifications=specifications, prices=prices, experiences=experiences)
        result = graph.invoke({"research": research})
        report = result["report"]
        self.assertEqual(calls, [
            ("specifications", ["small"]), ("prices", ["old"]), ("experiences", ["ready", "old"]),
        ])
        self.assertEqual(research.model_dump(), before)
        self.assertEqual(report.advice.eligible_candidate_ids, ["ready", "old"])
        self.assertEqual(report.advice.incompatible_candidate_ids, ["small", "over"])
        self.assertEqual(report.advice.next_step, "compare_candidates")
        self.assertEqual(len(report.advice.tradeoffs), 2)
        self.assertEqual(report.advice.tradeoffs[0].evidence_ids, ["ready-price", "refreshed-price"])
        self.assertEqual(report.advice.preference_findings[0].id, "review-1")
        self.assertTrue(report.advice.user_confirmation_required)

    def test_unavailable_specialist_leaves_pending_evidence(self) -> None:
        def prices(*_):
            raise SpecialistUnavailable

        item = candidate("unknown", observation("screen", "screen_inches", 55))
        report = build_research_graph(prices=prices).invoke({"research": self.session(item)})["report"]
        self.assertEqual(report.advice.pending_candidate_ids, ["unknown"])
        self.assertEqual(report.advice.next_step, "verify_evidence")
        self.assertEqual(report.specialists[0].status, "unavailable")

    def test_stale_automatic_rejection_is_refreshed_but_user_exclusion_stays(self) -> None:
        expired = candidate("expired", observation("expired-price", "price_try", 33_000),
                            observation("expired-screen", "screen_inches", 55))
        excluded = candidate("excluded", observation("excluded-screen", "screen_inches", 55))
        research = self.session()
        complete_research(research, [expired, excluded])
        self.assertEqual(expired.status, "eliminated")
        expired.evidence[0].checked_at -= timedelta(days=2)
        excluded.status = "eliminated"

        requested = []

        def prices(_, candidates):
            requested.extend(item.id for item in candidates)
            return {"expired": [observation("fresh-price", "price_try", 28_000)]}

        report = build_research_graph(prices=prices).invoke({"research": research})["report"]
        self.assertEqual(requested, ["expired"])
        self.assertEqual(report.advice.eligible_candidate_ids, ["expired"])
        self.assertEqual(report.advice.pending_candidate_ids, [])
        self.assertEqual(expired.status, "eliminated")

    def test_live_price_without_source_cannot_use_a_fixture_as_fallback(self) -> None:
        live = observation("source-missing", "price_try", 32_000).model_copy(update={"mode": "live"})
        item = candidate(
            "mixed", live, observation("demo-price", "price_try", 24_000),
            observation("screen", "screen_inches", 55),
        )
        result = assess_compatibility(self.brief, item)
        self.assertEqual(result.status, "pending")
        self.assertEqual(result.checks[0].evidence_ids, ["source-missing"])

    def test_decision_support_respects_an_existing_user_elimination(self) -> None:
        excluded = candidate(
            "excluded", observation("price", "price_try", 28_000),
            observation("screen", "screen_inches", 55),
        ).model_copy(update={"status": "eliminated", "reason": "User chose to exclude this model."})
        report = build_research_graph().invoke({"research": self.session(excluded)})["report"]
        self.assertEqual(report.compatibility[0].status, "eligible")
        self.assertEqual(report.advice.eligible_candidate_ids, [])
        self.assertEqual(report.advice.next_step, "review_decisions")
