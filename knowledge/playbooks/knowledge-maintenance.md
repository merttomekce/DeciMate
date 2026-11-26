---
type: Playbook
title: Knowledge Maintenance
description: Authoring, provenance, and validation for the shared bundle.
status: stable
sources:
  - id: okf
    resource: https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md
    title: Open Knowledge Format v0.3 specification
---
# Knowledge maintenance

Read [the index](../index.md) and [current state](../current.md), then follow the notes relevant to the task. Write notes in English and use ordinary relative Markdown links.

- Give each concept a distinct purpose and YAML frontmatter with `type`, `title`, and `description`. Use `status: draft` for proposals, and add sources and slide or section locators for claims derived from a document.
- Link new notes from their directory's `index.md`. Keep subdirectory indexes and `log.md` free of frontmatter. Keep the bundle version in the root index.[^okf]
- Keep proposal intent, accepted choices, and actual results explicit in the body. Add human verification metadata only after a human reviews the concept against its sources.
- Update the note where a change belongs. Add an entry in the [log](../log.md) for substantive changes and update the current state when the milestone or next action changes.

## Validate the bundle

From the repository root, run the upstream validator against `knowledge/`. The example uses [uv](https://docs.astral.sh/uv/) to provide PyYAML in an isolated environment.

```sh
okf_temp_dir=$(mktemp -d)
curl --fail --silent --show-error --location \
  'https://raw.githubusercontent.com/open-knowledge-format/open-knowledge-format/527e81aff55992be21507e97004286789126f88c/skills/okf-generate/scripts/validate.py' \
  --output "$okf_temp_dir/validate.py" &&
  uv run --no-project --with PyYAML==6.0.3 "$okf_temp_dir/validate.py" knowledge --strict
```

Review semantic consistency and source accuracy in the same PR. The validator reads bundle structure and metadata.

[^okf]: Open Knowledge Format v0.3, sections 3–5 and 8–9.
