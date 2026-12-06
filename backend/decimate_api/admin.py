from argparse import ArgumentParser
from collections.abc import Callable
from datetime import UTC, datetime
from os import environ
from pathlib import Path
import re
from time import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, StrictBool
from starlette.concurrency import run_in_threadpool

from .activity import Activity, Area, Outcome, list_activity
from .compatibility import CompatibilityAssessment, assess_compatibility
from .local_accounts import AccountSession, LocalAccounts, ManagedAccount, require_local_request
from .research_models import AttributeEvidence, CandidateStatus, Category, Constraint, EventKind, Evidence, NeedsField, NeedsReading, NeedsTurn
from .research_store import ResearchStore


class AccountUpdate(BaseModel):
    enabled: StrictBool


class AccountPage(BaseModel):
    accounts: list[ManagedAccount]
    next_offset: int | None


class RunSummary(BaseModel):
    id: str
    updated_at: datetime
    category: Category
    mode: Literal["demo", "model"]
    confirmed: bool
    researched: bool
    replies: int
    products: int
    test: bool


class RunsPage(BaseModel):
    runs: list[RunSummary]
    next_offset: int | None


class AuditBrief(BaseModel):
    min_budget_try: int | None
    budget_try: int | None
    min_screen_inches: float | None


class AuditProduct(BaseModel):
    id: str
    name: str
    status: CandidateStatus
    failed_constraints: list[Constraint]
    evidence_count: int
    verified_count: int
    checks: CompatibilityAssessment | None
    details: "AuditProductDetails | None" = None


class AuditSource(BaseModel):
    kind: str
    source_url: str
    checked_at: datetime
    text: str


class AuditProductDetails(BaseModel):
    indexed_sources: list[AuditSource]
    description: str
    model_code: str | None
    saved_reason: str
    evidence: list[Evidence]
    attributes: list[AttributeEvidence]


class AuditFollowUp(BaseModel):
    field: NeedsField
    answered: bool


class AuditStep(BaseModel):
    at: datetime
    kind: EventKind
    status: CandidateStatus | None
    evidence_count: int


class RunAudit(BaseModel):
    document_counts: dict[str, dict[str, int]]
    confirmed: bool
    brief: AuditBrief
    follow_ups: list[AuditFollowUp]
    candidates: list[AuditProduct]
    steps: list[AuditStep]
    test_conversation: "TestConversation | None" = None


class TestConversation(BaseModel):
    request: str
    turns: list[NeedsTurn]
    readings: list[NeedsReading]
    follow_up: str | None


class ActivityPage(BaseModel):
    events: list[Activity]
    next_before: int | None


class AdminOverview(BaseModel):
    accounts: int
    enabled_accounts: int
    administrators: int
    active_sessions: int
    research_runs: int
    completed_runs: int
    events_24h: int
    errors_24h: int
    rejected_24h: int
    search_configured: bool


def make_admin_guard(accounts: LocalAccounts) -> Callable[[Request, Response], AccountSession]:
    def require_admin(request: Request, response: Response) -> AccountSession:
        require_local_request(request)
        session = accounts.current(request)
        if session is None or not session.account.admin:
            raise HTTPException(403, "Administrator access is required.")
        response.headers["Cache-Control"] = "no-store"
        return session

    return require_admin


def admin_router(
    accounts: LocalAccounts,
    store: ResearchStore,
    revoke_model: Callable[[str], None],
    *,
    search_configured: bool,
    scraping_store: Any = None,
    require_admin_dep: Callable[[Request, Response], AccountSession] | None = None,
) -> APIRouter:
    require_admin = require_admin_dep or make_admin_guard(accounts)

    router = APIRouter(prefix="/api/admin", tags=["administration"], dependencies=[Depends(require_admin)])
    Offset = Annotated[int, Query(ge=0, le=1_000_000)]
    IdFilter = Annotated[str | None, Query(pattern=r"^[a-f0-9]{32}$")]
    Administrator = Annotated[AccountSession, Depends(require_admin)]

    @router.get("/overview")
    def overview() -> AdminOverview:
        current = int(time())
        with accounts.database() as db:
            count, enabled, admins = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(enabled), 0), COALESCE(SUM(admin), 0) FROM accounts",
            ).fetchone()
            sessions = db.execute("SELECT COUNT(*) FROM account_sessions WHERE expires_at > ?", (current,)).fetchone()[0]
            events, errors, rejected = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(outcome = 'error'), 0), COALESCE(SUM(outcome = 'rejected'), 0) FROM activity WHERE at >= ?",
                (current - 86_400,),
            ).fetchone()
        runs, completed = store.totals()
        sources_active = bool(scraping_store is not None and scraping_store.has_enabled_sources())
        return AdminOverview(
            accounts=count, enabled_accounts=enabled, administrators=admins, active_sessions=sessions,
            research_runs=runs, completed_runs=completed, events_24h=events, errors_24h=errors, rejected_24h=rejected,
            search_configured=search_configured or sources_active,
        )

    @router.get("/activity")
    def activity(
        before: Annotated[int | None, Query(gt=0)] = None, area: Area | None = None,
        outcome: Outcome | None = None, target: IdFilter = None, actor: IdFilter = None, subject: IdFilter = None,
    ) -> ActivityPage:
        with accounts.database() as db:
            rows = list_activity(db, before=before, area=area, outcome=outcome, target=target, actor=actor, subject=subject)
        return ActivityPage(events=rows[:40], next_before=rows[39].id if len(rows) > 40 else None)

    @router.get("/accounts")
    def list_accounts(
        offset: Offset = 0, query: Annotated[str, Query(max_length=32)] = "",
        state: Literal["all", "enabled", "disabled", "admin"] = "all",
    ) -> AccountPage:
        rows = accounts.list_managed(offset, query.strip().lower(), state)
        return AccountPage(accounts=rows[:50], next_offset=offset + 50 if len(rows) > 50 else None)

    @router.patch("/accounts/{account_id}")
    async def update_account(account_id: str, payload: AccountUpdate, request: Request) -> dict[str, bool]:
        request.state.audit_enabled = payload.enabled
        sessions = await run_in_threadpool(accounts.set_enabled, account_id, payload.enabled)
        for session_id in sessions:
            revoke_model(session_id)
        return {"enabled": payload.enabled}

    @router.post("/accounts/{account_id}/revoke-sessions")
    async def revoke_account_sessions(account_id: str) -> dict[str, int]:
        sessions = await run_in_threadpool(accounts.revoke_sessions, account_id)
        for session_id in sessions:
            revoke_model(session_id)
        return {"revoked": len(sessions)}

    @router.get("/research")
    def list_research(offset: Offset = 0) -> RunsPage:
        rows = store.recent_for_audit(offset)
        return RunsPage(
            runs=[
                RunSummary(
                    id=research.id, updated_at=updated_at.replace(tzinfo=UTC), category=research.brief.category,
                    mode=research.mode, confirmed=research.confirmed, researched=research.researched,
                    replies=len(research.needs_turns), products=len(research.candidates), test=research.test,
                )
                for research, updated_at in rows[:30]
            ],
            next_offset=offset + 30 if len(rows) > 30 else None,
        )

    @router.get("/research/{research_id}")
    def audit_research(research_id: str, administrator: Administrator) -> RunAudit:
        saved = store.get_for_audit(research_id)
        if saved is None:
            raise HTTPException(404, "Research session not found.")
        research, owner = saved
        include_details = research.test and owner == administrator.account.id
        sources = store.indexed_sources_for_audit(research_id) if include_details else {}
        return RunAudit(
            document_counts=store.document_counts(research_id),
            confirmed=research.confirmed,
            brief=AuditBrief(
                min_budget_try=research.brief.min_budget_try,
                budget_try=research.brief.budget_try, min_screen_inches=research.brief.min_screen_inches,
            ),
            test_conversation=TestConversation(
                request=research.request, turns=research.needs_turns, readings=research.needs_readings,
                follow_up=research.follow_up,
            ) if include_details else None,
            follow_ups=[AuditFollowUp(field=turn.field, answered=turn.answer is not None) for turn in research.needs_turns],
            steps=[AuditStep(at=event.at, kind=event.kind, status=event.status, evidence_count=len(event.evidence_ids))
                   for event in reversed(research.history[-40:])],
            candidates=[
                AuditProduct(
                    id=item.id, name=item.name if include_details else f"Product {number}",
                    status=item.status, failed_constraints=item.failed_constraints,
                    evidence_count=len(item.evidence) + len(item.attributes),
                    verified_count=sum(fact.verification == "verified" for fact in (*item.evidence, *item.attributes)),
                    checks=assess_compatibility(research.brief, item) if research.confirmed else None,
                    details=AuditProductDetails(
                        indexed_sources=sources.get(item.id, []),
                        description=item.note, model_code=item.model_code, saved_reason=item.reason,
                        evidence=item.evidence, attributes=item.attributes,
                    ) if include_details else None,
                )
                for number, item in enumerate(research.candidates, start=1)
            ],
        )

    return router


def main() -> None:
    parser = ArgumentParser(description="Set up or manage a local administrator.")
    parser.add_argument("action", choices=("setup", "grant", "revoke"))
    parser.add_argument("username")
    args = parser.parse_args()
    default = Path(__file__).resolve().parents[1] / "data" / "decimate.sqlite3"
    database_path = Path(environ.get("DECIMATE_DB_PATH", str(default)))
    accounts = LocalAccounts(database_path.with_suffix(".accounts.sqlite3"))
    accounts.start()
    username = args.username.strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,32}", username):
        parser.error("Use a valid local username.")
    if args.action == "setup":
        try:
            code = accounts.prepare_admin_setup(username)
        except ValueError as exc:
            parser.error(str(exc))
        print(f"http://127.0.0.1:5173/admin/setup#{username}:{code}")
        return
    if not accounts.set_admin(username, admin=args.action == "grant"):
        parser.error("No enabled local account has that username.")
    print("Administrator role updated.")


if __name__ == "__main__":
    main()
