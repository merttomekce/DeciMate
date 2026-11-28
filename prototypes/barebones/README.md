# DeciMate Barebones Prototype

Standalone snapshot of v0.1 from commit `9bcf6e2`. It runs on separate ports and stores its own SQLite file. Use this snapshot to reproduce the original demo flow.

Run these commands in separate terminals from the repository root. Requirements are Node.js 22.12 or newer, npm, uv, and Python 3.13.

```sh
cd prototypes/barebones/backend
uv sync --locked
uv run --locked uvicorn decimate_api.main:app --host 127.0.0.1 --port 8001
```

```sh
cd prototypes/barebones/frontend
npm ci
npm run dev
```

Open [Barebones](http://127.0.0.1:5174/). Enter **I want a TV, at least 50 inches, up to 30,000 TL for movies.** Confirm the brief and run demo research. The synthetic catalog and saved decisions stay local to this snapshot.
