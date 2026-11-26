# DeciMate

DeciMate is a proposed agent-powered product research web prototype for people who compare products but struggle to choose. It turns a conversation into a confirmed needs brief, gathers evidence, and keeps a decision map that explains why each candidate is shortlisted, pending, or eliminated.

The first demonstration targets 6–10 candidates and Turkey-focused offers. A TV for PS5 and movies is the example scenario. The flow should adapt to other product categories and accept user-supplied links.

## Project status

The repository contains the project kickoff, the shared knowledge base, and a runnable React and FastAPI scaffold. The web page reports whether it can reach the API. [Current status](knowledge/current.md)

## Run locally

Use Node.js 22.12 or newer, npm, and uv. The backend uses Python 3.13. Run the following commands in separate terminals from the repository root.

**Backend**

```sh
cd backend
uv sync --locked
uv run --locked uvicorn decimate_api.main:app --host 127.0.0.1 --port 8000 --reload
```

**Frontend**

```sh
cd frontend
npm ci
npm run dev
```

Open [the frontend](http://127.0.0.1:5173/). It should show **API connected**. Vite forwards `/api` requests to FastAPI on port 8000 during local development. The [health response](http://127.0.0.1:8000/api/health) and [API documentation](http://127.0.0.1:8000/docs) are also available directly.

## Verify changes

Run these checks from the repository root.

```sh
uv --directory backend run --locked python -m unittest discover -s tests
npm --prefix frontend run build
```

## Start here

| Topic | Where to look |
| --- | --- |
| Shared project knowledge | [OKF bundle](knowledge/index.md) |
| Proposed workflow and technology | [Scope](knowledge/scope.md) · [Architecture](knowledge/concepts/architecture.md) |
| Work for four contributors | [Roadmap](knowledge/roadmap.md) · [Team workstreams](knowledge/team.md) |
| Demo checks and unresolved choices | [Acceptance](knowledge/acceptance.md) · [Open questions](knowledge/questions.md) |
| Contributing | [Team workflow](CONTRIBUTING.md) · [Agent instructions](AGENTS.md) |
| Interface design | [Shared design guidance](DESIGN.md) · [Team skills](CONTRIBUTING.md#design-work) |

Project knowledge lives in Markdown and YAML using [Open Knowledge Format v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md). Open `knowledge/index.md` on GitHub or in a Markdown editor.
