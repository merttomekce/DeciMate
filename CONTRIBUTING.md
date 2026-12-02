# Contributing to DeciMate

Start with the [current state](knowledge/current.md), pick a small deliverable from the [roadmap](knowledge/roadmap.md), and agree on its owner with the team. The [workstreams](knowledge/team.md) show where responsibilities meet.

Create a branch from `main`. Keep each PR focused. Describe the intended behavior, how you checked it, and any open decisions that affect review. Ask a teammate to review changes that affect their workstream.

For knowledge changes, update the closest existing note and link new notes from their directory index. Use [the maintenance playbook](knowledge/playbooks/knowledge-maintenance.md) to validate the bundle before review. Record live run results with their inputs and environment.

Keep provider keys, tokens, browser sessions, and private user research out of commits, review text, and examples. Use synthetic fixtures or public source references for shared testing.

## Architecture diagrams

Use [Visualize 1.0.109](.agents/skills/visualize/SKILL.md) to review shared database relationships and handoffs between source collection, retrieval, and agents. The repository pins the Codex Visualize plugin skill so teammates can use the same diagram workflow. Start with a Mermaid diagram for static relationships and use an interactive visual when the team needs to explore how a change propagates.

## Design work

Open the repository in Codex after cloning or pulling. Codex discovers the shared skills from the repository root. If a personal copy also appears in the skill picker, select the entry under this repository's `.agents/skills/`.

| Surface | Repository skill | Pinned upstream |
| --- | --- | --- |
| Landing page | [Hallmark 2.0.0](.agents/skills/hallmark/SKILL.md) | [Nutlope/hallmark](https://github.com/Nutlope/hallmark/tree/04977e15f3dfd6ee4b74c887dac3eb52665d6c92/skills/hallmark) |
| Brief, decision map, and evidence panel | [Impeccable 4.11.1](.agents/skills/impeccable/SKILL.md) | [pbakaus/impeccable](https://github.com/pbakaus/impeccable/tree/2fc5e1459efbbf06d92c7306517c286bf12490cf/.agents/skills/impeccable) |

Use one skill to implement a surface. A second skill can review it. Record approved choices shared by the landing page and app in [DESIGN.md](DESIGN.md). Update a shared skill through a PR that records the new upstream revision.
