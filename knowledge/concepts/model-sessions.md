---
type: Architecture
title: Model Sessions
description: Provider boundary and credential lifecycle.
status: draft
sources:
  - id: proposal
    resource: ../references/proposal.md
  - id: owasp
    resource: https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html
    title: OWASP Session Management Cheat Sheet
---
# Model sessions

## Hosted workspace

The public build keeps primary and optional vision credentials in tab memory for up to 30 minutes. Reload or disconnect clears access. Cloud requests relay the selected key to a fixed provider endpoint. Loopback requests originate in the browser and require CORS and browser permission. Local photos and keys stay on the device. Model replies, research and evidence pass through the hosted service.

Hosted research uses a temporary store per request, runs discovery within the function and returns agent events and review evidence to the browser. Local model calls resume by replaying the request with the replies, which can repeat discovery. Specialists depend on available evidence. No-model searches use samples. Provider usage can be billable.

## Local installation

The user can connect a local or self-hosted OpenAI-compatible endpoint with its base URL, model ID, and optional key. For cloud BYOK, the user chooses a provider and supplies a key. The Python backend must be able to reach the selected endpoint. Check tool calling and structured output with each demo configuration.[^proposal]

Keep the provider key in backend memory for the session. Give the browser an opaque session ID in an HttpOnly cookie. Disconnect or expiry clears the key. Saved research can be restored after reconnecting. Provider keys stay out of the database, browser storage, logs, and exports.[^proposal]

During implementation, agree on session lifetime, cookie settings for the deployment, and log redaction. Review the cookie and session handling before any shared deployment. See [open questions](../questions.md) and the [session check](../acceptance.md).[^owasp]

## First application integration

- The feature router lives under `/api/agent-model`. Session GET, POST, and DELETE inspect, test and connect, and disconnect. The LangGraph report and model explanation have separate research endpoints so candidate checks can run without model access.
- The sidebar's **Model settings** page is the shared management screen. Guests can connect, test and disconnect a model for the current browser session. Signed-in users can also manage their saved presets. Returning to research keeps the connected session.
- Without a connected model, automated research answers common recommendation questions using saved compatibility results and verified trade-offs. Advice does not edit the brief or choose a product.
- Cloud mode uses an explicit BYOK key and the configured provider's HTTPS API. Supported providers are OpenAI, Anthropic, Gemini, Mistral AI (`https://api.mistral.ai/v1`), and OpenRouter. Local mode posts to an OpenAI-compatible endpoint. Defaults allow loopback hosts; a backend operator can allow specific additional hosts using `DECIMATE_LOCAL_MODEL_HOSTS`.
- `POST /api/agent-model/session/test` re-verifies the active session key without re-transmitting it, `ConnectionStatus.has_api_key` exposes only a boolean indicator (`••••••••` in the UI), `POST /api/agent-model/profiles/remove` removes a saved non-secret preset, and upstream HTTP `429` rate limits return HTTP `429` without echoing API keys. Specifying a Model ID is optional: cloud connections default per provider (`gpt-4o-mini`, `claude-sonnet-4-20250514`, `gemini-3.5-flash-lite`, `mistral-small-latest`, `openrouter/auto`) and local endpoints auto-detect from `GET /v1/models` with `"default"` fallback. Gemini requests target `https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent` and treat Gemini `400 INVALID_ARGUMENT` (`API key not valid`) as key rejection.
- The browser receives an opaque HttpOnly, SameSite=Strict session cookie. HTTPS deployments add Secure. The backend registry expires after 30 minutes, clears on disconnect or process shutdown, and is scoped to one API process. Run one worker for this first implementation.
- The Vite development proxy preserves the browser-facing Host header so the model API can match it against Origin. Hosted deployments need the equivalent host and scheme forwarding.
- Upstream authentication errors are reported separately from connection and same-origin errors. The API returns a fixed message for a missing or rejected model key.
- With a model connected, **New research** uses it to draft the brief. The confirmed brief and user-supplied product excerpts go to the model for extraction. DeciMate checks each name, quotation and numeric observation against its excerpt. An excerpt counts as verified when the user marks it checked. Product discovery and fetching sources are specialist adapter work.
- **Analyze with model** runs the LangGraph report and asks the connected model to explain it. Python applies candidate rules and the user controls the final choice. Saved research preserves its original mode. Demo research can start when the app has no connected model.
- Local accounts save reusable endpoint, provider and model ID presets in the account database next to the research database. Each account's most recently saved preset loads after sign-in. The earlier shared `model-profiles.sqlite3` file is preserved for existing installations. Old settings can be saved again under an account.
- The local account password is stored as a salted scrypt hash. Persistent sessions use a seven-day HttpOnly cookie and a token hash in SQLite. Research and presets are scoped to the account. Existing research without an owner stays in the shared guest workspace. Signing out ends the account's model session and clears its key from backend memory.
- API tests exercise model research, preserved evidence, demo isolation and profile persistence with an OpenAI-compatible test transport. An isolated browser test covered saving and restoring settings, drafting a brief, extracting quoted evidence and requesting a decision explanation with an OpenAI-compatible test endpoint.
- On 2026-12-03, a local oMLX browser smoke test used two synthetic TV excerpts. The model drafted the 30,000 TL and 50-inch brief, extracted both products, and explained the LangGraph result. The 55-inch TV passed and the 43-inch TV failed the screen constraint. The explanation displayed Markdown as plain text.

[^proposal]: DeciMate Project Proposal, slides 8–9.
[^owasp]: OWASP Session Management Cheat Sheet.

The shopping composer checks the active session before sending each message. With an active connection, the model handles the conversation even in a saved automated research session or an unconfirmed brief.

In connected chat, DeciMate uses Needs and Compatibility and Decision Support with the saved evidence. An investigation request can run configured specification, price, and review specialists through LangGraph before DeciMate summarizes findings. Explicit shortlist and final choice requests use the same validated research state changes as the product controls.

The conversation displays an in-flight message immediately and shows a typing indicator while the connected model works. The saved reply appears when the request completes. Failed sends restore the draft for retry.

The primary model setup starts with Local or Cloud and loads the live model catalog. Local discovery uses the validated endpoint and its optional key. Cloud discovery uses recognizable key prefixes to select a single provider, or asks the user to choose the provider for an ambiguous key. Signed-in users automatically save a non-secret preset after a successful connection test. Preset cards restore the endpoint or provider and selected model after reload. API keys remain scoped to the active session. A preset can reuse the active key for the same provider or normalized local endpoint.

## Photo model selection

The primary model runs research, chat and specialist model calls. It also handles Second Hand photos when verified. A separate local or cloud vision connection takes precedence for photos only. Its key and endpoint stay in the session and do not change primary presets. Authentication, expiration, disconnection and key reuse are scoped to the connection role and account session. Signing out clears both. After a separate session expires, the seller must reconnect or explicitly choose **Use primary model**.

Model catalogs may advertise image input. The app treats this as a hint. The connection test requests a small JSON object and accepts a usable text response even if JSON is unverified. The UI then calls `POST /api/agent-model/session/vision` with the role and public connection ID. It sends a generated JPEG of randomized colored shapes. This extra provider request can incur charges. The server caches the result per session and serializes simultaneous checks. **Test images** forces a fresh check.

- **Supported** means the model returned the correct three colors and shapes in order as JSON.
- **Unsupported** means the endpoint explicitly rejected image input.
- **Unknown** covers an unchecked connection, an inconclusive response, a timeout or a temporary provider error. A model that can interpret images may still fail the check.
- **Disconnected** means the session has no active connection.

Structured JSON indicates that a check returned the requested JSON structure. The application still validates every draft. The public connection ID binds each photo request to the connection displayed to the seller. The HttpOnly cookie and account session authorize it. [Second-hand offers](evidence.md#second-hand-offers) describes seller controls.
