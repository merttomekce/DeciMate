from argparse import ArgumentParser
from collections.abc import Callable
from datetime import UTC, datetime
from os import environ
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, StrictBool
from starlette.concurrency import run_in_threadpool

from .compatibility import CompatibilityAssessment, assess_compatibility
from .local_accounts import LocalAccounts, ManagedAccount, require_local_request
from .research_models import CandidateStatus, Category, Constraint, NeedsField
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


class RunsPage(BaseModel):
    runs: list[RunSummary]
    next_offset: int | None


class AuditBrief(BaseModel):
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


class AuditFollowUp(BaseModel):
    field: NeedsField
    answered: bool


class RunAudit(BaseModel):
    confirmed: bool
    brief: AuditBrief
    follow_ups: list[AuditFollowUp]
    candidates: list[AuditProduct]


def admin_router(accounts: LocalAccounts, store: ResearchStore, revoke_model: Callable[[str], None]) -> APIRouter:
    def require_admin(request: Request, response: Response) -> None:
        require_local_request(request)
        session = accounts.current(request)
        if session is None or not session.account.admin:
            raise HTTPException(403, "Administrator access is required.")
        response.headers["Cache-Control"] = "no-store"

    router = APIRouter(prefix="/api/admin", tags=["administration"], dependencies=[Depends(require_admin)])
    Offset = Annotated[int, Query(ge=0, le=1_000_000)]

    @router.get("/accounts")
    def list_accounts(offset: Offset = 0) -> AccountPage:
        rows = accounts.list_managed(offset)
        return AccountPage(accounts=rows[:50], next_offset=offset + 50 if len(rows) > 50 else None)

    @router.patch("/accounts/{account_id}")
    async def update_account(account_id: str, payload: AccountUpdate) -> dict[str, bool]:
        sessions = await run_in_threadpool(accounts.set_enabled, account_id, payload.enabled)
        for session_id in sessions:
            revoke_model(session_id)
        return {"enabled": payload.enabled}

    @router.get("/research")
    def list_research(offset: Offset = 0) -> RunsPage:
        rows = store.recent_for_audit(offset)
        return RunsPage(
            runs=[
                RunSummary(
                    id=research.id, updated_at=updated_at.replace(tzinfo=UTC), category=research.brief.category,
                    mode=research.mode, confirmed=research.confirmed, researched=research.researched,
                    replies=len(research.needs_turns), products=len(research.candidates),
                )
                for research, updated_at in rows[:30]
            ],
            next_offset=offset + 30 if len(rows) > 30 else None,
        )

    @router.get("/research/{research_id}")
    def audit_research(research_id: str) -> RunAudit:
        research = store.get_for_audit(research_id)
        if research is None:
            raise HTTPException(404, "Research session not found.")
        return RunAudit(
            confirmed=research.confirmed,
            brief=AuditBrief(budget_try=research.brief.budget_try, min_screen_inches=research.brief.min_screen_inches),
            follow_ups=[AuditFollowUp(field=turn.field, answered=turn.answer is not None) for turn in research.needs_turns],
            candidates=[
                AuditProduct(
                    id=item.id, name=f"Product {number}", status=item.status, failed_constraints=item.failed_constraints,
                    evidence_count=len(item.evidence),
                    verified_count=sum(fact.verification == "verified" for fact in item.evidence),
                    checks=assess_compatibility(research.brief, item) if research.confirmed else None,
                )
                for number, item in enumerate(research.candidates, start=1)
            ],
        )

    return router


def main() -> None:
    parser = ArgumentParser(description="Grant or revoke an existing, enabled local account's admin role.")
    parser.add_argument("action", choices=("grant", "revoke"))
    parser.add_argument("username")
    args = parser.parse_args()
    default = Path(__file__).resolve().parents[1] / "data" / "decimate.sqlite3"
    database_path = Path(environ.get("DECIMATE_DB_PATH", str(default)))
    accounts = LocalAccounts(database_path.with_suffix(".accounts.sqlite3"))
    accounts.start()
    if not accounts.set_admin(args.username.strip().lower(), admin=args.action == "grant"):
        parser.error("No enabled local account has that username.")
    print("Administrator role updated.")


if __name__ == "__main__":
    main()
