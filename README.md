# DeciMate

DeciMate is a proposed agent-powered product research web prototype for people who compare products but struggle to choose. It turns a conversation into a confirmed needs brief, gathers evidence, and keeps a decision map that explains why each candidate is shortlisted, pending, or eliminated.

The first demonstration targets 6–10 candidates and Turkey-focused offers. A TV for PS5 and movies is the example scenario. The flow should adapt to other product categories and accept user-supplied links.

## Project status

The repository includes a local buying workspace with saved research, a brief editor, candidate comparison, a decision map, and decision history. Start a TV or laptop demo or add a candidate from a source you checked. [Current status](knowledge/current.md)

The original v0.1 demo is also available as the [standalone Barebones Prototype](prototypes/barebones/README.md). Its ports and database are separate from the app at the repository root.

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

Open [the frontend](http://127.0.0.1:5173/). Vite forwards `/api` requests to FastAPI on port 8000 during local development. The [health response](http://127.0.0.1:8000/api/health) and [API documentation](http://127.0.0.1:8000/docs) are also available directly.

Choose the **Television** example. Draft and confirm the brief, then run demo research. Inspect an elimination in **Candidates** and compare up to three candidates in **Compare**. Raise the budget to 35,000 TL to reconsider Vista 55 while Compact 43 stays eliminated. Try a manual elimination and undo, then save a final choice and reopen the research.

The **Candidates** view also accepts a product name, source URL, and optional price, model code, and screen size. Only mark the source checked when you verified the observations. Unchecked prices and specifications remain pending when required by the brief. The app records source links for your review, and demo research uses synthetic TV and laptop records.

Research is saved locally in `backend/data/decimate.sqlite3`. Set `DECIMATE_DB_PATH` when starting the API to use a different SQLite file. The demo and manual research flow run without provider credentials.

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
