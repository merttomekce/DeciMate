"""Stateless demo. No local accounts, database, background workers or model credentials."""
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ValidationError

from backend.decimate_api.chat_controls import apply_brand_control
from backend.decimate_api.decisions import apply_choice, complete_research, confirm_brief, select_candidate
from backend.decimate_api.needs_analysis import initialize_needs, pending_field, record_reply
from backend.decimate_api.research_adapters import FixtureCatalog, extract_demo_brief
from backend.decimate_api.research_models import Brief, DecisionRequest, NeedsAnswer, Research, ResearchRequest
from backend.decimate_api.scraping.comparison import build_comparison

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class DemoAction(BaseModel):
    action: Literal["draft", "needs-reply", "brief", "discover", "comparison", "decision", "selection", "result-source"]
    research: Research | None = None
    payload: dict | None = None
    target: str | None = None


@app.post("/api/demo")
def demo(command: DemoAction):
    state = command.research
    payload = command.payload or {}
    try:
        if command.action == "draft":
            message = ResearchRequest.model_validate(payload).request
            state = Research(request=message, brief=extract_demo_brief(message))
            initialize_needs(state)
            return state
        if not state:
            raise HTTPException(400, "Start a demo search first.")
        if command.action == "needs-reply":
            answer = NeedsAnswer.model_validate(payload)
            field = pending_field(state, answer)
            if answer.answer and apply_brand_control(state, answer.answer):
                return state
            reading = extract_demo_brief(
                answer.answer or "", budget_reply=field == "budget",
                screen_reply=field == "screen", category_reply=field == "category",
            )
            record_reply(state, answer, field, reading)
        elif command.action == "brief":
            confirm_brief(state, Brief.model_validate(payload))
        elif command.action == "comparison":
            return build_comparison(state)
        elif not state.confirmed:
            raise HTTPException(409, "Confirm your requirements first.")
        elif command.action == "discover":
            if state.mode == "model":
                raise HTTPException(409, "Reconnect your model before discovery.")
            if not state.researched:
                complete_research(state, FixtureCatalog().discover(state.brief))
            state.discovery_status = "completed"
        elif command.action == "result-source":
            if command.target not in ("all", "used", "other"):
                raise HTTPException(400, "Unknown source.")
            state.result_source = command.target
        else:
            identifier = payload.get("candidate_id") if command.action == "selection" else command.target
            candidate = next((c for c in state.candidates if c.id == identifier), None)
            if command.action == "decision" and candidate:
                apply_choice(state, candidate, DecisionRequest.model_validate(payload))
            elif command.action == "selection" and (candidate or identifier is None):
                select_candidate(state, candidate)
            else:
                raise HTTPException(404, "Product not found.")
        return state
    except ValidationError:
        raise HTTPException(422, "Check the demo input and try again.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
