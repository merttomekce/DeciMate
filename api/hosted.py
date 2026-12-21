"""Per-request model access for the public build. No persistent server sessions."""
import asyncio
import hmac
import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from backend.decimate_api.agents.contracts import SpecialistUnavailable
from backend.decimate_api.listing_routes import PHOTO_PROMPT
from backend.decimate_api.listings import Draft
from backend.decimate_api.local_accounts import LocalAccounts
from backend.decimate_api.model_connection.catalog import CloudCatalogRequest, recognizable_provider
from backend.decimate_api.model_connection.config import CloudConnection, LocalConnection
from backend.decimate_api.model_connection.gateway import (
    CLOUD_ENDPOINTS, ImageUnsupported, ModelGateway, ModelKeyRejected, ModelRateLimited,
    ModelUnavailable, model_json,
)
from backend.decimate_api.model_connection.routes import agent_model_router
from backend.decimate_api.model_connection.discovery import build_discovery, DiscoveryUnavailable
from backend.decimate_api.model_connection.sessions import COOKIE_NAME, ModelSessions
from backend.decimate_api.model_connection.vision import challenge
from backend.decimate_api.research_models import Evidence, Research, SourceDocument, now
from backend.decimate_api.scraping.attributes import canonical_attribute_key
from backend.decimate_api.research_store import ResearchStore, documents
from backend.decimate_api.scraping.engine import DiscoveryCoordinator
from backend.decimate_api.scraping.registry import ScrapingStore

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, error):
    # FastAPI's default 422 body can echo credentials.
    return JSONResponse({"detail": "Invalid model request."}, status_code=422)


class Command(BaseModel):
    action: Literal["catalog", "test", "challenge", "vision", "photo", "draft", "needs-reply",
                    "discover", "analysis", "run"]
    cloud: CloudConnection | CloudCatalogRequest | None = None
    research: Research | None = None
    reviews: list[tuple[str, SourceDocument]] = Field(default_factory=list)
    reviews_signature: str | None = None
    state_signature: str | None = None
    payload: dict = Field(default_factory=dict)
    answers: list[str] = Field(default_factory=list, max_length=24)


class BrowserCall(Exception):
    pass


def _signature(body: dict) -> str:
    secret = os.environ.get("DECIMATE_HOSTED_SOURCE_SECRET")
    if not secret or len(secret) < 32:
        raise HTTPException(503, "Configure DECIMATE_HOSTED_SOURCE_SECRET to preserve hosted research sources.")
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hmac.new(secret.encode(), canonical, sha256).hexdigest()


def source_signature(research_id: str, reviews: list[tuple[str, SourceDocument]]) -> str:
    return _signature({"research_id": research_id,
                       "reviews": [[candidate_id, doc.model_dump(mode="json")] for candidate_id, doc in reviews]})


def evidence_signature(research: Research) -> str:
    return _signature({"research_id": research.id, "candidates": [
        {"id": candidate.id, "name": candidate.name, "note": candidate.note,
         "listing_id": candidate.listing_id, "model_code": candidate.model_code,
         "evidence": [item.model_dump(mode="json") for item in candidate.evidence],
         "attributes": [item.model_dump(mode="json") for item in candidate.attributes]}
        for candidate in research.candidates]})


class Gateway(ModelGateway):
    """Only fixed cloud origins are reachable. A local model runs in the user's browser context."""

    def __init__(self, answers):
        super().__init__()
        self.answers = iter(answers)
        self.pending = None

    async def complete(self, connection, system, prompt, *, max_tokens, photo=None):
        if isinstance(connection, LocalConnection):
            answer = next(self.answers, None)
            if answer is None:
                self.pending = dict(system=system, prompt=prompt, max_tokens=max_tokens)
                raise BrowserCall()
            return answer[:24000]
        reply = await super().complete(connection, system, prompt, max_tokens=max_tokens, photo=photo)
        return reply.replace(connection.api_key.get_secret_value(), "[redacted]")

    async def _cloud(self, connection, messages, max_tokens):
        # Keep the serverless bundle small and never accept client-supplied provider URLs.
        provider = connection.provider
        url = CLOUD_ENDPOINTS[provider]
        key = connection.api_key.get_secret_value()
        if recognizable_provider(key) not in (None, provider):
            raise ModelKeyRejected
        model = connection.model
        if provider == "gemini":
            model = model.removeprefix("gemini/").removeprefix("models/")
        headers = {"Authorization": "Bearer " + key}
        token_field = "max_tokens"
        if provider == "anthropic":
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            url += "/v1/messages"
            user = messages[1]["content"]
            if isinstance(user, list):
                data = user[1]["image_url"]["url"].split(",", 1)[1]
                user = [user[0], {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}]
            body = dict(model=model, system=messages[0]["content"], messages=[{"role": "user", "content": user}], max_tokens=max_tokens)
        else:
            if provider == "gemini":
                url += "/openai"
            if provider == "openai":
                token_field = "max_completion_tokens"
            url += "/chat/completions"
            body = {"model": model, "messages": messages, token_field: max_tokens}
        async with httpx.AsyncClient(timeout=35, trust_env=False, follow_redirects=False) as client:
            response = await client.post(url, json=body, headers=headers)
            response.raise_for_status()
            data = response.json()
        if provider == "anthropic":
            return "".join(part["text"] for part in data["content"] if part["type"] == "text")
        return data["choices"][0]["message"]["content"]


def evidence_specialist(field):
    """Resolve only structured observations from the same candidate, retaining source age."""
    def collect(brief, candidates):
        observations = {}
        for candidate in candidates:
            for item in candidate.attributes:
                key = item.key or canonical_attribute_key(item.name)
                if key != field or not item.source_id or not item.quote or not item.source_url:
                    continue
                value = item.normalized_value
                if (item.verification != "verified" or not item.checked_at or not item.checked_at.tzinfo
                        or item.checked_at > now() or type(value) not in (int, float) or value <= 0):
                    continue
                identifier = sha256(f"{candidate.id}/{field}/{item.id}".encode()).hexdigest()
                observations.setdefault(candidate.id, []).append(Evidence(
                    id=identifier, field=field, value=value, source_label=item.source_label,
                    source_url=item.source_url, checked_at=item.checked_at, mode="live",
                    source_id=item.source_id, quote=item.quote, verification="verified",
                ))
        if not observations:
            raise SpecialistUnavailable("No additional structured observations.")
        return observations
    return collect


def review_snapshot(store, command):
    """Keep retrieved passage IDs stable across browser model round trips."""
    with store.engine.connect() as db:
        rows = db.execute(select(documents).where(documents.c.kind.in_(("review", "rating")))
                          .order_by(documents.c.candidate_id, documents.c.id)).mappings()
        found = [(row["candidate_id"], SourceDocument.model_validate(dict(row))) for row in rows]
    if not found:
        return {}
    retained = [(cid, doc) for cid, doc in command.reviews if doc.kind not in ("review", "rating")]
    updated = retained + found
    return {"reviews": updated, "reviews_signature": source_signature(command.research.id, updated)}


async def workflow(command, gateway, connection, directory, public_origin="https://decimate-eight.vercel.app", emit=None):
    # Reuse the local route handlers and decision graph with an isolated, short-lived store.
    state = command.research
    if command.action != "draft" and (not state or not state.id.isalnum()):
        raise HTTPException(409, "Open your saved research first.")
    store = ResearchStore(directory / "request.db")
    try:
        store.start()
        sources = ScrapingStore(store.engine)
        sources.start()
        if state:
            if state.test or len(state.candidates) > 150:
                raise HTTPException(422, "Invalid hosted research.")
            has_evidence = any(candidate.evidence or candidate.attributes for candidate in state.candidates)
            if has_evidence and (not command.state_signature or not hmac.compare_digest(
                command.state_signature, evidence_signature(state)
            )):
                raise HTTPException(422, "Hosted research evidence could not be verified.")
            store.create(state)
            if command.reviews:
                if not command.reviews_signature or not hmac.compare_digest(
                    command.reviews_signature, source_signature(state.id, command.reviews)
                ):
                    raise HTTPException(422, "Hosted research sources could not be verified.")
                store.save(state, 1, sources=command.reviews)
        coordinator = DiscoveryCoordinator(store, sources, gateway=gateway)
        if command.action == "discover":
            if not state.confirmed:
                raise HTTPException(409, "Confirm your requirements first.")
            job_id = sources.create_job(state.id, state.brief.category)

            def progress(message):
                if emit and not gateway.pending:
                    emit({"current": message, "steps": sources.activity_steps(job_id)})

            # Finish before returning. Vercel need not keep a background process alive.
            await coordinator._execute_job(job_id, state.id, "", connection, on_progress=progress)
            if gateway.pending:
                raise BrowserCall()
            result = store.get(state.id)[0]
            steps = sources.activity_steps(job_id)
            if result.discovery_status == "failed" and not result.candidates:
                progress("Checking for other web sources")
                discover = build_discovery()
                if discover is None:
                    raise HTTPException(503, "Live product sources returned no products and web search is not configured.")
                try:
                    web_sources = await discover(state.brief, state.result_source)
                except DiscoveryUnavailable:
                    raise HTTPException(502, "Live product sources and web search are temporarily unavailable.") from None
                if not web_sources:
                    raise HTTPException(502, "Live product sources and web search returned no products.")
                steps.append({"name": "Web search", "status": "completed"})
                if emit:
                    emit({"current": "Checking web results", "steps": steps.copy()})
                sessions = ModelSessions()
                token, _ = sessions.connect(connection, None)
                async def discovered_sources(_brief):
                    return web_sources

                router = agent_model_router(store, LocalAccounts(directory / "accounts.db"), gateway=gateway,
                                            sessions=sessions, public_origin=public_origin,
                                            discover_sources=discovered_sources)
                search_api = FastAPI()
                search_api.include_router(router)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=search_api),
                                             base_url="https://workspace.invalid", cookies={COOKIE_NAME: token}) as web_client:
                    web_response = await web_client.post(f"/api/agent-model/research/{state.id}/run")
                if gateway.pending:
                    raise BrowserCall()
                if web_response.is_error:
                    raise HTTPException(web_response.status_code, "Web search results could not be analyzed.")
                result = Research.model_validate(web_response.json())
                result.discovery_status = "completed"
                result.discovery_error = None
                steps.append({"name": "Web results", "status": "completed"})
            if emit:
                emit({"current": "Preparing product results", "steps": steps})
            with store.engine.connect() as db:
                rows = db.execute(select(documents).order_by(documents.c.candidate_id,
                                                             documents.c.checked_at, documents.c.id)).mappings()
                reviews = [(row["candidate_id"], SourceDocument.model_validate(dict(row))) for row in rows]
            signature = source_signature(result.id, reviews) if reviews else None
            return {"value": result, "reviews": reviews, "reviews_signature": signature,
                    "state_signature": evidence_signature(result), "steps": steps}

        sessions = ModelSessions()
        token, _ = sessions.connect(connection, None)
        # A local browser replays prior answers. Only the first tool call may fetch pages.
        replay = command.action == "needs-reply" and len(command.answers) >= 2 and isinstance(connection, LocalConnection)
        router = agent_model_router(store, LocalAccounts(directory / "accounts.db"), gateway=gateway,
                                    sessions=sessions, coordinator=None if replay else coordinator,
                                    public_origin=public_origin,
                                    specialists={"specifications": evidence_specialist("screen_inches"),
                                                 "prices": evidence_specialist("price_try")})
        api = FastAPI()
        api.include_router(router)
        path = "/api/agent-model/research"
        if command.action != "draft":
            path += "/" + state.id + "/" + command.action
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="https://workspace.invalid",
                                     cookies={COOKIE_NAME: token}) as client:
            response = await client.post(path, json=command.payload)
        if gateway.pending:
            raise BrowserCall()
        if response.is_error:
            detail = response.json().get("detail")
            raise HTTPException(response.status_code, detail if isinstance(detail, str) else "Check your research input.")
        value = response.json()
        returned_research = Research.model_validate(value["research"] if command.action == "analysis" else value)
        result = {"value": value, "state_signature": evidence_signature(returned_research)}
        if command.action == "needs-reply":
            result.update(review_snapshot(store, command))
        return result
    except BrowserCall:
        if command.action == "needs-reply" and command.answers:
            return {"call": gateway.pending, **review_snapshot(store, command)}
        raise
    finally:
        store.close()


async def discovery_stream(command, request):
    # One queue per HTTP request. Disconnecting also cancels outstanding work.
    queue = asyncio.Queue()

    async def produce():
        try:
            result = await execute(command, request, queue.put_nowait)
            queue.put_nowait({"result": jsonable_encoder(result)})
        except HTTPException as exc:
            queue.put_nowait({"detail": exc.detail})
        except Exception:
            queue.put_nowait({"detail": "Search interrupted. Please try again."})

    task = asyncio.create_task(produce())
    try:
        while True:
            event = await queue.get()
            yield json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
            if "current" not in event:
                break
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@app.post("/api/hosted")
async def hosted(command: Command, request: Request):
    if request.headers.get("x-decimate-client") != "workspace":
        raise HTTPException(403, "Open the workspace to use a model.")
    if command.action == "discover" and request.headers.get("accept") == "application/x-ndjson":
        return StreamingResponse(discovery_stream(command, request), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})
    return await execute(command, request)


async def execute(command, request, emit=None):
    gateway = Gateway(command.answers)
    try:
        if command.action == "catalog":
            if not command.cloud:
                raise HTTPException(422, "Choose a cloud provider.")
            return {"value": await gateway.catalog(command.cloud)}
        if command.action == "challenge":
            photo, expected = challenge()
            return {"value": {"photo": photo, "expected": expected}}
        if command.cloud and not isinstance(command.cloud, CloudConnection):
            raise HTTPException(422, "Check provider, key and model.")
        connection = command.cloud or LocalConnection(mode="local", base_url="http://localhost", model="browser")
        if command.action in ("vision", "photo", "test"):
            photo = command.payload.get("photo")
            if command.action == "test":
                system, prompt = 'Return exactly {"status":"OK"} as JSON.', "Connection test"
            elif command.action == "vision":
                system = 'Return JSON with key "objects" and three lowercase "color shape" strings from left to right.'
                prompt = "Colors: red, green, blue, orange, purple. Shapes: circle, square, triangle."
            else:
                system, prompt = PHOTO_PROMPT, "Draft the listing."
            if command.action != "test" and command.cloud and (not isinstance(photo, str) or len(photo) > 3900000):
                raise HTTPException(413, "Choose a smaller photo.")
            text = await gateway.complete(connection, system, prompt, max_tokens=900, photo=photo)
            if command.action == "photo":
                return {"value": Draft.model_validate_json(model_json(text[:12000]))}
            return {"value": model_json(text[:4096])}

        with TemporaryDirectory() as directory:
            async with asyncio.timeout(100):
                return await workflow(command, gateway, connection, Path(directory), str(request.base_url).rstrip("/"), emit)
    except BrowserCall:
        return {"call": gateway.pending}
    except ImageUnsupported:
        raise HTTPException(400, "Image input unsupported.") from None
    except ModelKeyRejected:
        raise HTTPException(401, "Provider rejected the API key.") from None
    except ModelRateLimited:
        raise HTTPException(429, "Provider rate limit reached. Try later.") from None
    except (ModelUnavailable, TimeoutError):
        raise HTTPException(502, "Model or source unavailable. Try again.") from None
    except (ValidationError, ValueError):
        raise HTTPException(422, "Check the model response or research input.") from None
