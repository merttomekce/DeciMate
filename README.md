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

Choose **Television** or **Laptop**, or describe your own purchase. The conversation remembers the original request and any answers in the same saved session. DeciMate asks one follow-up at a time if a constraint is missing. Review or edit the draft, then select **Confirm and find products**. The demo uses synthetic records. Compare results, inspect evidence, and save a choice in the same session.

Research is saved locally in `backend/data/decimate.sqlite3`. Set `DECIMATE_DB_PATH` when starting the API to use a different SQLite file. The demo and manual research flow run without provider credentials.

### Run the agents with a model

Open **Model connection** and select **Cloud** to connect OpenAI, Anthropic, Gemini, or OpenRouter with a provider key. For **Local**, enter the model ID and a backend-reachable OpenAI-compatible endpoint, such as `http://127.0.0.1:11434/v1` for a locally running Ollama server. Use **Connect and test** to verify the configuration. [Model session details](knowledge/concepts/model-sessions.md)

After connecting, select **New research** and draft a brief with the model. Confirm the brief, then paste product links and relevant excerpts into **Research with model**. DeciMate asks the model to extract candidates and uses the supplied excerpts to check quotes, price and screen size. Only mark a source checked after reviewing it.

In **Decision**, select **Analyze with model**. DeciMate checks the candidates using Python and LangGraph, then asks the model to explain the results. Review the evidence and make the final choice yourself. A saved model research session requires a model connection to run more research or analysis.

### Create a local account

On the **Sign in** screen, select **Create an account**, choose a username and password, and confirm your password. Research and history created while signed in belong to that account. Select **Continue as guest** on the sign-in screen to open the shared guest workspace and its existing research.

While signed in, select **Save settings** in **Model connection** to save the endpoint, model ID and provider to your account. Your latest saved settings fill the form after sign-in. Settings saved by earlier versions in the shared profile store can be entered and saved again in your account. Enter any required model API key again after sign-out, disconnect, expiration or an API restart. When no model is connected, **New research** opens the demo workflow.

For connected-model product search, set `DECIMATE_TAVILY_API_KEY` in the backend process environment. The browser does not collect search credentials or product excerpts. Automatic search sends only the supported product category and numeric constraints to Tavily, and the model extracts observations from returned excerpts. These observations remain unverified. When search is unavailable, the confirmed brief remains saved for retry. The existing API also accepts manually supplied excerpts for integration tests and operator workflows.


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
