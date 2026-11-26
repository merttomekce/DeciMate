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

[^proposal]: DeciMate Project Proposal, slides 8–9.
[^owasp]: OWASP Session Management Cheat Sheet.
