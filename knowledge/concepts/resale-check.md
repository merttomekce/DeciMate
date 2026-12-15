---
type: Verification Record
title: Second-hand listing checks
description: Automated checks of the photo draft, mixed-source recommendations and withdrawal.
---
# Second-hand listing checks

On 2026-12-15 Codex ran automated checks on the working tree of `codex/secondhand-bronze` with temporary SQLite databases.

- The backend suite (`python -m unittest discover -s tests` in the backend environment) passed 69 tests. The discovery integration test used two accounts, a guest, mocked retail responses and a mocked model. It checked the confirmation gate, seller-only actions, draft isolation, edited publication, price and category filters, duplicate prevention on repeat discovery, separate offers for the same model, pending specifications, both sources in chat and withdrawal.
- The frontend build passed. A headless Chrome walkthrough used a local OpenAI-compatible test double and the Hackathon-26 demo photo. The browser sent JPEG content, displayed the test draft, accepted corrections and published and withdrew the listing. The opening and form were inspected at desktop and phone widths. The phone toolbar and history disclosure were rechecked after adjusting the scroll area.
- The checks used simulated product and model responses. Live vision accuracy, live merchant access and physical camera capture remain unverified.
