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

The user can connect a local or self-hosted OpenAI-compatible endpoint with its base URL, model ID, and optional key. For cloud BYOK, the user chooses a provider and supplies a key. The Python backend must be able to reach the selected endpoint. Check tool calling and structured output with each demo configuration.[^proposal]

Keep the provider key in backend memory for the session. Give the browser an opaque session ID in an HttpOnly cookie. Disconnect or expiry clears the key. Saved research can be restored after reconnecting. Provider keys stay out of the database, browser storage, logs, and exports.[^proposal]

During implementation, agree on session lifetime, cookie settings for the deployment, and log redaction. Review the cookie and session handling before any shared deployment. See [open questions](../questions.md) and the [session check](../acceptance.md).[^owasp]

## First application integration

- The feature router lives under `/api/agent-model`. Session GET, POST, and DELETE inspect, test and connect, and disconnect. The LangGraph report and model explanation have separate research endpoints so candidate checks can run without model access.
- Cloud mode uses an explicit BYOK key and the configured provider's HTTPS API. The first providers are OpenAI, Anthropic, Gemini, and OpenRouter. Local mode posts to an OpenAI-compatible endpoint. Defaults allow loopback hosts; a backend operator can allow specific additional hosts using `DECIMATE_LOCAL_MODEL_HOSTS`.
- The browser receives an opaque HttpOnly, SameSite=Strict session cookie. HTTPS deployments add Secure. The backend registry expires after 30 minutes, clears on disconnect or process shutdown, and is scoped to one API process. Run one worker for this first implementation.
- The Vite development proxy preserves the browser-facing Host header so the model API can match it against Origin. Hosted deployments need the equivalent host and scheme forwarding.
- Upstream authentication errors are reported separately from connection and same-origin errors. The API returns a fixed message for a missing or rejected model key.
- With a model connected, **New research** uses it to draft the brief. The confirmed brief and user-supplied product excerpts go to the model for extraction. DeciMate checks each name, quotation and numeric observation against its excerpt. An excerpt counts as verified when the user marks it checked. Product discovery and fetching sources are specialist adapter work.
- **Analyze with model** runs the LangGraph report and asks the connected model to explain it. Python applies candidate rules and the user controls the final choice. Saved research preserves its original mode. Demo research can start when the app has no connected model.
- The local workspace saves reusable endpoint, provider and model ID presets in `model-profiles.sqlite3` next to the research database. The most recently saved preset loads when the app opens. Provider keys remain in backend session memory.
- API tests exercise model research, preserved evidence, demo isolation and profile persistence with an OpenAI-compatible test transport. An isolated browser test covered saving and restoring settings, drafting a brief, extracting quoted evidence and requesting a decision explanation with an OpenAI-compatible test endpoint.
- On 2026-12-03, a local oMLX browser smoke test used two synthetic TV excerpts. The model drafted the 30,000 TL and 50-inch brief, extracted both products, and explained the LangGraph result. The 55-inch TV passed and the 43-inch TV failed the screen constraint. The explanation displayed Markdown as plain text.

[^proposal]: DeciMate Project Proposal, slides 8–9.
[^owasp]: OWASP Session Management Cheat Sheet.
