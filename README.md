# DeciMate

[Open the DeciMate demo](https://decimate-eight.vercel.app/) without installing anything. Try the TV and laptop examples. The demo uses sample products and processes search details through a stateless Python function. The last 20 searches, listing drafts saved as demo listings and their photos stay in this browser. Clear the site's storage to remove them. Accounts and shared listings require the local version.

Open **Model settings** to enable model research and live source discovery. Choose Cloud and enter your own provider key or select a local OpenAI-compatible server on localhost. For Ollama, set `OLLAMA_ORIGINS=https://decimate-eight.vercel.app`, restart Ollama and allow browser access to your local network. The primary model can also handle photos after verification. A separate Vision model is optional.

Hosted keys expire after 30 minutes, disconnect or page reload. Cloud keys and selected images pass through the Vercel function to the provider. Local model keys and image inputs go directly to your loopback server. Even with local inference, DeciMate processes search data and model responses online. Provider charges, hosting quotas and source availability apply.

Vercel follows GitHub `main` for production and builds previews for development branches. The root `vercel.json` selects Vite demo mode and packages `api/demo.py` and `api/hosted.py`. Normal development and production builds without demo mode use the full FastAPI backend.

### Hosted source signing setup

Before deploying model research, generate a unique random secret for each Vercel environment. For example, `python -c "import secrets; print(secrets.token_urlsafe(48))"` generates a suitable value. Do not put it in Git, `vercel.json`, or a public frontend variable.

In the Vercel project, open **Settings → Environment Variables**. Add `DECIMATE_HOSTED_SOURCE_SECRET` as a **Secret** for **Production**; add a different value for **Preview** if preview deployments run model research. Use at least 32 characters and keep each environment's value unchanged across deployments. Save the variables, then deploy the code so the new deployment receives them. [Vercel environment variable instructions](https://vercel.com/docs/environment-variables/managing-environment-variables).

The server signs the browser's source bundle and candidate evidence with this value. If it is missing, hosted model research returns HTTP 503. After deployment, start a new research, discover products, reload the page, and confirm that the saved sources still appear. Existing browser research with unsigned evidence cannot be resumed; start a new research for it. Changing the secret later invalidates previously signed browser research.

Successfully refreshed product detail pages replace that host's live RAG evidence for the same candidate. Live offers expire after 1 day, matching the decision engine's price freshness rule; live reviews and specifications expire after 30 days. Manual and fixture documents do not expire. Re-run discovery to refresh expired evidence.

DeciMate is a proposed agent-powered product research web prototype for people who compare products but struggle to choose. It turns a conversation into a confirmed needs brief, gathers evidence, and keeps a decision map that explains why each candidate is shortlisted, pending, or eliminated.

The first demonstration targets 6–10 candidates and Turkey-focused offers. A TV for PS5 and movies is the example scenario. The flow should adapt to other product categories and accept user-supplied links.

## Project status

The local shopping workspace includes saved conversations, a shortlist and product comparisons. A separate administrator workspace includes account controls, research audits and an activity log. [Current status](knowledge/current.md)

The original v0.1 demo is also available as the [standalone Barebones Prototype](prototypes/barebones/README.md). Its ports and database are separate from the app at the repository root.

## Run locally

Use Node.js 22.12 or newer, npm, and uv. The backend uses Python 3.13.

### VS Code

Open the repository root in VS Code. On a fresh checkout run `uv sync --directory backend --locked` and `npm ci --prefix frontend` once. Select **DeciMate** in **Run and Debug** and press **Ctrl+F5** (**Run Without Debugging**). VS Code starts FastAPI and Vite and opens [DeciMate](http://127.0.0.1:5173/) in your default browser once the frontend can reach the API. **Shift+F5** stops both processes. Restart after backend changes.

### Separate terminals

Run the following commands in separate terminals from the repository root.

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

Choose **Television** or **Laptop**, or describe a purchase and select **Find products**. Once the conversation starts, the desktop workspace keeps it on the left and shows editable needs and recommendations on the right. The conversation and results stack on smaller screens. To revise an existing search, send a message or select **Edit needs**. Existing shortlist choices are retained when the brief changes.

DeciMate asks for the product type or missing price guidance, and clarifies conflicting limits. It accepts optional details such as color, width, weight, storage, and use cases. A minimum price, a maximum price and an approximate target have separate meanings. Use a label such as **Material: aluminum** for an extra requirement, or add it in the needs editor. Explicit requirements affect eligibility when supported by evidence. Supported preferences move products higher within matching results. Results are grouped by whether they match, need verification, or fall outside the request. The demo uses synthetic records.

Use **Add to shortlist** to save candidates, including options that still need verification. Open **Shortlist** to compare up to three saved products from the same conversation. **Remove from shortlist** leaves the product in the conversation. **Hide from results** moves it to **Hidden by you**, where **Restore to results** brings it back. Choosing a product saves the final preference separately.

Research is saved locally in `backend/data/decimate.sqlite3`. Set `DECIMATE_DB_PATH` when starting the API to use a different SQLite file. The demo runs without provider credentials.

### Run the agents with a model

Open **Model settings** from the sidebar and select **Cloud** to connect a provider with an API key. For **Local**, enter a backend-reachable OpenAI-compatible endpoint, such as `http://127.0.0.1:11434/v1` for a locally running Ollama server, and optionally specify the model ID. Use **Connect and test** to verify the configuration, then go back to research. Guests can connect and test a model for the current session. [Model session details](knowledge/concepts/model-sessions.md)

After connecting, select **New research** to use the model for the brief, follow-up replies, and revisions. Set `DECIMATE_TAVILY_API_KEY` in the backend process environment for connected-model discovery. Automatic search uses the category, numeric constraints and supported color and dimension terms. The model extracts observations from the returned excerpts. These observations remain unverified. When search is unavailable, the confirmed brief and any existing candidates stay saved for retry. The model API also accepts supplied excerpts for integration workflows.

With a model connected, ask for suggestions or compare options in **Conversation**, including in an earlier saved demo session. The assistant uses the current brief, recent messages and stored product evidence. Advice leaves the brief and search results intact. Explicit requirements still go through the brief rules.

### Create a local account

On the **Sign in** screen, select **Create an account**, choose a username and password, and confirm your password. Research and history created while signed in belong to that account. Select **Continue as guest** on the sign-in screen to open the shared guest workspace and its existing research.

While signed in, select **Save settings** on **Model settings** to save the endpoint, model ID and provider to your account. Your latest saved settings fill the form when you reopen the page. Settings saved by earlier versions in the shared profile store can be entered and saved again in your account. Enter any required model API key again after sign-out, disconnect, expiration or an API restart. When no model is connected, **New research** opens the demo workflow.

### Open the administration workspace

For the first administrator, run this command from the repository root on the API machine, with the same `DECIMATE_DB_PATH` setting as the API. Open the generated local link within one hour and choose a password. The link can be used once.

```sh
uv --directory backend run --locked python -m decimate_api.admin setup admin
```

To grant or revoke administrator access for an existing user, run the corresponding command on the API machine.

```sh
uv --directory backend run --locked python -m decimate_api.admin grant USERNAME
uv --directory backend run --locked python -m decimate_api.admin revoke USERNAME
```

Sign in and select **Admin workspace** from the account menu. In **Research**, **Test a buying request** runs the same Needs Analysis and decision rules used by customers. The administrator who starts a test can see the test messages, extracted and applied fields, Decision Map, product descriptions, evidence and decision history. Connected model tests can provide a source excerpt. Customer audits use anonymized product labels and follow-up metadata.

**Overview** shows local usage and operation outcomes. **Accounts** supports searching users, enabling or disabling sign-in, and ending active sessions. **Activity log** shows 30 days of operational metadata with timestamps, outcomes and request durations. Filter by area, outcome, account or run, and export the visible results as CSV. The application records event metadata without copying chat text, request bodies or credentials into the activity log.

## Verify changes

Run these checks from the repository root.

```sh
uv --directory backend run --locked python -m unittest discover -s tests
backend\.venv\Scripts\python.exe -m unittest discover -s tests
npm --prefix frontend run build
```

## Scraping architecture & supported websites

DeciMate separates **general web scraping** (`GenericAdapter`, `scraping_strategy="general"`) from **site-specific scraping** (`scraping_strategy="site_specific"` and `official_api`). The research planner (`backend/decimate_api/scraping/planner.py`) sends clean product category queries only and keeps filter values (`Brand`, `Color`, `Connectivity`, `Switch type`, cosmetics attributes, price bounds) out of the initial search query. Site-specific adapters discover available filter controls dynamically (`backend/decimate_api/scraping/filters.py`) and record unmatched requirements as `unsupported_filter` so they remain active for deterministic evaluation in `compatibility.py`.

| Source | Adapter | Strategy | Live Status (2026-12-20) & Compliance Notes |
| --- | --- | --- | --- |
| Akakçe | `akakce` | `site_specific` | Working (`HTTP 200`, category paths + `/arama/?q=` for arbitrary categories). Separates `discovery_source` from direct retailer offers & `comparison_product_url`; respects `robots.txt` parameter bans. |
| Fiyatgetir | `fiyatgetir` | `site_specific` | Working (`HTTP 200`, robots-permitted `/Default/SearchSuggest`, `/products/<slug>`, and `/p/<slug>` detail offers/specs). Outbound `/Redirect/Market` offer links are surfaced without being crawled. |
| Amazon Türkiye | `amazon_tr` | `official_api` / `site_specific` | Working (`public_html` mode via robots-permitted `/s?k=`, dynamic `#s-refinements` filters, `/dp/<ASIN>` detail specs). Uses Creators API v1 automatically when `DECIMATE_AMAZON_CREATORS_*` secrets are configured. |
| Gratis Türkiye | `gratis` | `site_specific` | Working (`HTTP 200`, category `...-c-<id>` pages + Product JSON-LD detail enrichment). Never calls disallowed `/search` or `?query=`/`?brand=` params. |
| Rossmann Türkiye | `rossmann_tr` | `site_specific` | Working (`HTTP 200`, category pages + dynamic `?filters[...]` facets with disallowed `dir=`/`categoryId=` stripped + detail JSON-LD). |
| Eve Shop | `eveshop_tr` | `site_specific` | Working (`HTTP 200`, Shopify predictive search `/search/suggest.json` with 4s spacing to avoid HTML burst 429 limits). |
| Cimri | `cimri` | `site_specific` | Blocked (`HTTP 403` Cloudflare verification challenge `cf-mitigated: challenge`; `robots.txt` disallows `/arama` and `/api/`). Stopped without bypass. |
| Sephora Türkiye | `sephora_tr` | `site_specific` | Blocked (`HTTP 403` Akamai WAF on `/robots.txt` and category pages). Stopped without bypass. |
| Watsons Türkiye | `watsons_tr` | — | Removed from active integration scope (historical SQLite records preserved, source deactivated). |
| Custom sites | `generic` | `general` | Dynamically locates JSON-LD `SearchAction` or HTML `<form>` search endpoints without predefined category restrictions. |

### Normalization, provenance, pagination & adding new adapters

All adapters emit `RawProductListing` records normalized into `NormalizedCandidate` and backward-compatible `Candidate` fields (`discovery_source`, `discovery_sources`, `retailer_name`, `retailer_product_url`, `comparison_product_url`, `brand`, `currency`, `original_price_try`, `discount_pct`, `product_url`, `source_name`, `category`, `variants`, `availability`). Centralized defaults in `backend/decimate_api/scraping/models.py` cap discovery at `2` pages and `12` unique products per source (`45` overall per run), configurable via `source.config`. Bilingual aliases in `backend/decimate_api/scraping/attributes.py` support general electronics/peripherals (`switch_type`, `keyboard_layout`, `hot_swappable`, `connectivity`) and cosmetics (`shade`, `skin_type`, `coverage`, `finish`, `product_form`, `volume`, `spf`, `ingredients`, `skin_concerns`). Missing values remain `pending` and are never treated as failures or fabricated.

To add a new website: implement the `SourceAdapter` protocol in `backend/decimate_api/scraping/adapters/<site>.py`, register it in `adapters/__init__.py`, and add it via Admin Web Scraping Management (or `DEFAULT_SOURCES` in `scraping/registry.py`). Errors classify cleanly by stage and kind (`connection_error`, `timeout`, `access_restricted`, `robots_blocked`, `empty_results`, `extraction_failure`) so one blocked site never stops other sources.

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
