---
type: Decision
title: D-002 Search Provider
description: Open choice between Tavily and SearXNG.
status: draft
sources:
  - id: proposal
    resource: ../references/proposal.md
---
# D-002 · Search provider

**State** Open.

The proposal names Tavily and SearXNG as candidates for the URL discovery adapter.[^proposal]

Run both against the same fixed set of Turkish product and exact-model queries. Record relevant manufacturer and seller links, duplicate or wrong-variant rate, latency, setup and access constraints, and cost assumptions. Keep query inputs and evidence with the [verification record](../templates/verification.md).

Both options can feed the same normalized URL discovery contract. Keep user links as a second input path. Select a provider after review and update this record with the evidence, date, and rationale.

[^proposal]: DeciMate Project Proposal, slides 5 and 8.
