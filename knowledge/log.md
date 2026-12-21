# Update log

## 2026-12-21

- Added five rotating [Research examples](../DESIGN.md#application) to the empty composer. Chromium checks covered a complete loop, focus, typed and example input, mobile wrapping and the static reduced-motion hint.

- **Fix**. Made [account listings](concepts/evidence.md#second-hand-offers) private by default and required explicit marketplace sharing on creation. Tests covered guest and second-account access, photo access, the listing library, and saved research and passages after migration.

- **Feature Comparison**. Removed User experience and its automatic model request. The Rating row shows the average and count. Written review summaries remain in product details and chat.

- **Rating retrieval and review questions**. Added separate live rating documents, passage search and audit counts. Connected shopping chat can request model-scoped review lookup, fetch missing reviews through enabled adapters and save summaries in product details. Hosted browser calls preserve signed review evidence. See [the evidence contract](concepts/evidence.md#customer-ratings-and-review-questions).
- **Verification**. Retrieved the two saved TV ratings by model from local SQLite. A later laptop search exposed a series-name collision across different Amazon identifiers. Discovery now separates these items and retrieval skips conflicting Amazon review and rating URLs. Mocked model and source tests exercised a new review fetch, a repeat lookup without another network request, a rating-only response, and signed hosted passage reuse. These checks do not establish live Amazon review availability.

- **Amazon Türkiye**. Added search card ratings, ASIN-scoped HTML and structured review extraction, a bounded public review page fallback, manual Amazon HTML import, and review passage persistence on recheck. Product details and comparisons distinguish rating counts from written samples. See [review evidence](concepts/evidence.md#amazon-türkiye-reviews).
- **Verification**. Mocked discovery and recheck saved and refreshed a written review for one TV. A separate public HTML check with the 50-inch, 30,000 TRY brief read ratings on 35 of 48 search cards before product caps. The three checked products exposed no inline text and their review pages returned HTTP 404. No written reviews were collected or summarized in that live check.

- **Update**. Fixed product matching accuracy for wearing-style / form-factor constraints (`product_needs.py`, `scraping/attributes.py`, `scraping/feature_evaluator.py`, `decisions.py`) so queries like `"Sadece kulak içi modeller getir."` extract `Wearing style: In-ear (required=True)` and mark over-ear/on-ear headphones (`Kulak Üstü` / `Kulak Üzerinde` / `Over-ear` / `On-ear`) as `EXCLUDE` instead of `MATCH`, while keeping unknown items `PENDING`. Added canonical `wearing_style` attribute mapping and Turkish possessive weight aliases (`Ürünün Ağırlığı`), fixed false substring alias collisions (`Model Numarası` → `shade`, `Bluetooth desteği var mı?: Hayır` → `connectivity: Hayır`), filtered credit-card installment table noise (`Dönem`, `Aylık Tutar`, `2x ay`, `3x ay`) in `normalize.py`, `amazon_tr.py`, and `ProductOption.tsx`, and unified `Türü` / `wearing_style` lookup in `comparison.py`. Added persistent manual `PENDING → MATCH` (`action="match"`, `EventKind="user_matched"`, `Candidate.manual_decision`) and `PENDING → EXCLUDE` controls in `research_models.py`, `decisions.py`, `feature_evaluator.py`, `research.ts`, and `ProductOption.tsx`. Fixed Akakçe completeness (`akakce.py`, `registry.py`, `engine.py`): merged JSON-LD + HTML listing cards instead of short-circuiting, removed the `if len(enriched) >= 3: return enriched` bug that discarded un-enriched listings, raised defaults (`max_products=32`, `min_interval=1.5`), added bounded concurrent offer redirect resolution (`asyncio.Semaphore(4)`), and ran independent website sources concurrently (`asyncio.Semaphore(4)`) inside `DiscoveryCoordinator._execute_job`. Skipped duplicate `budget`/`screen_size` requirements in `effective_requested_requirements` so `test_brand_filter.py` continues matching evidence-based limits cleanly.
- **Verification**. Targeted backend tests (`test_brand_filter`, `test_reviews_deletion_and_matching`, `test_research`: **15/15**), hosted tests (`tests/test_hosted.py`: **8/8**), and frontend `tsc --noEmit && vite build` (`328ms`) passed (full backend suite prior to the 1-line `effective_requested_requirements` fix was **125/126**). Live unmocked checks confirmed: **Tests A–C** (`JBL Tune 530BT` → `EXCLUDE`, `Anker Soundcore R50i` → `MATCH`, unknown → `PENDING`; manual `PENDING → MATCH` persisted across `_evaluate` and reverted on `undo`), **Test D** (`Amazon TR B0GT1Q6WDP`: extracted `Kulak Yerleştirme = Kulak Üstü` and `Form Faktörü = Kulak Üzerinde` mapped to `wearing_style`, `Ürünün Ağırlığı = 190 g` → `0.19 kg`, `shade_bug=False`, `bt_conn_bug=False`, `installment_noise=False`), and **Test E** (**Akakçe**: `76` raw items returned and `76` normalized in `19.67s` with 0 errors, vs ≤10 items / ~36s+ before).

- **Update**. Added public customer review & aggregate rating extraction (`adapters/base.py`, `adapters/amazon_tr.py`, `adapters/fiyatgetir.py`) with text deduplication and variant guards (`itemReviewed` model/name conflicts and Amazon `format-strip`), propagating `collected_reviews`, `average_review_rating`, and `review_count` through `normalize.py` and `matching.py`. Added `scraping/review_analyzer.py` (LLM batch analysis + grounded deterministic fallback, strict zero-review rule, conservative sample-size confidence cap) storing structured insights on `Candidate` strictly separate from verified specs and surfacing them in `ProductOption.tsx`, `scraping/comparison.py`, and `shopping_chat.py`. Added full conversation history deletion (`DELETE /api/research/{id}` + `ResearchStore.delete` + `ScrapingStore.delete_research_data` + `DiscoveryCoordinator.cancel_discovery` + `demo.ts` storage deletion + sidebar History delete icon & accessible confirmation modal in `App.tsx`). Added `scraping/feature_evaluator.py` (semantic + batched LLM per-requirement evaluation with Python grounding, false-substring protection for `Redmi`/`Redragon`/`Red switch`, `Bluetooth`→`Wireless` synonym, `USB-C` vs `Lightning` contradiction, missing `Waterproof`→`PENDING`, and strict `EXCLUDE > PENDING > MATCH` priority), integrated across `engine.py`, `scraping/routes.py`, and `model_connection/routes.py`. Updated `ProductOption.tsx` / `ShoppingConversation.tsx` / `styles.css` with `MATCH`/`PENDING`/`EXCLUDE` badges, per-card matched/unknown/contradicted summary, `Requested` vs `Detected` details, and **Customer reviews** section.
- **Verification**. Backend tests passed (**126/126**, incl. 7 new tests in `tests/test_reviews_deletion_and_matching.py`), hosted tests passed (**8/8**), frontend `tsc --noEmit && vite build` passed (`244ms`). Real live integration tests confirmed: **Akakçe** (`logitech g102`: 20 products, 2/2 direct retailer URLs, 5 real JSON-LD reviews, 4.0/5, `mixed` sentiment), **Gratis Türkiye** (`maskara`: 2/2 enriched, 20 real JSON-LD reviews, 4.4/5, `positive` sentiment praising `Coverage and finish`), **Fiyatgetir** (`apple earpods`: 4/4 direct retailer URLs resolved, 0 reviews -> `null` summary), **Amazon Türkiye** (`logitech mouse`: 48 products, 48/48 direct URLs, real 4.5/5 aggregate rating & 1,567 ratings, 0 unauthenticated review bodies -> `null` summary), and **Rossmann Türkiye** (`maskara`: 12 products, 1.0/5 aggregate rating, 0 review bodies -> `null` summary). Live browser check follows below.

- **Update**. Removed **Cimri** (`cimri`) and **Sephora Türkiye** (`sephora_tr`) from adapter registration/exports (deleted `scraping/adapters/cimri.py` and `sephora_tr.py`), `DEFAULT_SOURCES`, backend/frontend source maps, and active SQLite rows (`ScrapingStore.start()` deactivates persisted rows without deleting historical `ScrapeRunRow` records). Added safe SSRF-guarded redirect resolution & retailer product-URL verification (`scraping/redirects.py`) with marketplace sub-merchant canonicalization (`n11`, `Trendyol`, `Hepsiburada`, `Pazarama`, `PttAVM`, `idefix`, `Amazon Türkiye`, `Happy Center`), loop detection, and staging/non-product-path rejection. Enabled `ProductGroup` JSON-LD offer parsing (`adapters/base.py`), `AkakceAdapter` direct offer verification and `detail_limit=10`/`max_products=10`, and `FiyatgetirAdapter` HTTP `302` resolution of `/Redirect/Market` offers (`original_offer_url` retained separately from `retailer_product_url` and `comparison_product_url`). Fixed model-number stripping (`research_adapters.py`) and suffix-override query rewriting (`planner.py`) so `Edding 780 marker` searches preserve `780`. Added `CandidateOffer` + `original_offer_url` to `research_models.py` and `research.ts`. Updated `ProductOption.tsx` / `styles.css` to render direct **`Visit <Retailer>`** buttons, compact multi-offer direct link strips on cards, secondary `Price discovered via ...` attribution, concise **Retailer offers** / **Comparison source** sections, and domain-deduplicated `How it fits` source chips.
- **Verification**. Frontend `tsc --noEmit && vite build` passed (`238ms`). Hosted tests (`8/8`) and backend tests (`119/119`, plus `11/11` rerun of `test_scraping_cosmetics_and_categories.py` after planner/domain-map updates) passed. Live unmocked diagnostics (`diagnose_live.py` + targeted recheck) confirmed `CIMRI_ACTIVE: False`, `SEPHORA_ACTIVE: False`, `WATSONS_ACTIVE: False`, and **94/95 verified direct retailer offers** across all 4 target products (`Apple EarPods USB-C`: Akakçe `5/5`, FiyatGetir `1/1` via HTTP 302; `Edding 780 marker`: Akakçe `22/22` exact Edding 780, FiyatGetir `1/1` via HTTP 302; `Logitech mechanical keyboard`: Akakçe `21/22`, FiyatGetir `12/12` via HTTP 302; `Maybelline mascara`: Akakçe `24/24`, FiyatGetir `8/8` via HTTP 302). Live Chromium check on `http://127.0.0.1:5173/guest?research=93e756bde99f45b5ac3452cc9905d8ca` (`Logitech mechanical keyboard`, `5000 TL`, `24 products reviewed`) confirmed multi-offer `Visit <Retailer>` links pointing directly to external store pages (zero `/Redirect/Market` or `akakce.com` mislabeled as direct), deduplicated `How it fits` domain chips, and zero `Cimri`, `Sephora`, or `Watsons` text anywhere on the page.

- **Update**. Improved brand extraction and query translation (`product_needs.py`, `scraping/planner.py`) for queries like `Apple EarPods` and `Facial moisturizer` (`yüz nemlendirici`). Made `FiyatgetirAdapter` and `AkakceAdapter` brand-aware during discovery and detail enrichment, fixing a ranking-slice bug in `fiyatgetir.py` so brand-matching products are prioritized before capping. Added staging-host rejection (`mystagingwebsite.com`, `.staging.`, `.example.`, `.invalid`, `.local`, `.test`, `localhost`) and promotional SEO note stripping in `scraping/normalize.py` and `ProductOption.tsx`. Enforced 3-tier link labeling in `ProductOption.tsx` (`Visit Store` strictly for verified external retailer URLs; `(via <Source> link)` / `Open via <Source> (comparison link)` for `/Redirect/Market` redirects; `View on <Source> (comparison site)` for comparison-only pages) and fixed redirect/comparison source attribution to derive from the link's own host rather than `discoverySources[0]`. Added exponential cooldown backoff (`min(2**(n-1), 24) * cooldown_minutes`) for `restricted`/`blocked` sources in `scraping/registry.py`, emitted `blocked` agent event status in `scraping/engine.py`, and rendered `Blocked` in `AgentActivity.tsx` / `agentActivity.css`.
- **Verification**. Frontend `tsc --noEmit && vite build` passed (`222ms` before final 3-line label fix, re-verified after). Hosted tests (`8/8`) and backend tests (`119/119`, plus `11/11` rerun of `test_scraping_cosmetics_and_categories.py` after the `fiyatgetir.py` ranking fix) passed. Live unmocked diagnostics (`diagnose_live.py`) confirmed `WATSONS_ACTIVE: False`, **Akakçe** working (`32` keyboards / `31` EarPods, `3` direct links each), **Fiyatgetir** working on all 4 target queries (`Apple EarPods` `5/5`, `Logitech mechanical keyboard` `12/12` brand-matched after ranking fix, `Maybelline mascara` `8/8`, `Facial moisturizer` `8/8`; `32/33` `/Redirect/Market` comparison-redirect links), **Amazon Türkiye** (`15/15` direct links, `Switch type=Mechanical` + `Brand=Logitech` applied), **Gratis** (`2/2` direct), **Rossmann** (`12/12` direct), **Eve Shop** (`10/10` direct), and **Cimri** / **Sephora Türkiye** honestly `BLOCKED` (`HTTP 403`). Live Chromium verification on `http://127.0.0.1:5173/guest` (`Logitech mechanical keyboard`, `5000 TL`, `24 products reviewed`) confirmed no `"Visit Store"` mislabeling on comparison/redirect URLs, zero `mystagingwebsite.com` or SEO ad copy, and zero `Watsons` presence.

## 2026-12-20

- **Update**. Integrated **Fiyatgetir.com** (`scraping/adapters/fiyatgetir.py`) using robots-permitted `/Default/SearchSuggest`, `<article class="product-comparison-row">` category grids, and `/p/<slug>` detail offers/specs (storing outbound `/Redirect/Market` offer links without fetching them). Removed **Watsons** (`watsons_tr`) from `ADAPTER_REGISTRY`, `DEFAULT_SOURCES`, and active `ScrapingStore.list_sources()` while deactivating persisted legacy rows without deleting historical `ScrapeRunRow` records. Added separate `discovery_source`, `discovery_sources`, `retailer_name`, `retailer_product_url`, and `comparison_product_url` fields on `Candidate` / `NormalizedCandidate`, centralized pagination and per-source caps (`2` pages, `12` unique products/source, `45` overall), cleaned `schema.org` availability labels and noisy cookie/legal specs, improved `L'Oréal` / `30ml` vs `30 ml` / `100 ml` deduplication in `matching.py`, added `_resolve_category_path` to Cimri & Sephora, and wrapped Akakçe page-2 pagination fetches safely.
- **Update**. Updated product cards and `Details & sources` (`ProductOption.tsx`, `ShoppingConversation.tsx`, `WorkspaceIcon.tsx`, `styles.css`, `comparison.py`) with always-visible `Visit Store` / `Compare on <Source>` links, concise `Main offer`, `Other relevant offers`, cleaned `Product information`, `Source transparency`, optional `Price History`, and progressive `Show more` pagination. Fixed `Other relevant offers` thousands-comma parsing and leading `:` spec deduplication caught during browser verification.
- **Verification**. Backend tests passed (`119/119`), hosted tests passed (`8/8`), frontend `tsc --noEmit && vite build` passed. Real live diagnostics (`diagnose_live.py`) confirmed **Watsons** excluded (`WATSONS_ACTIVE: False`), **Fiyatgetir.com** returned real validated products across all 5 categories (`Mechanical keyboard` 12/12, `Wireless headphones` 12/12, `Laptop` 12/12, `Foundation` 12/12, `Moisturizer` 8/8), **Akakçe** 32/32, **Amazon Türkiye** 48/48, **Gratis** 2/2, **Rossmann** 12/12, **Eve Shop** 10/10 (plus 7/7 generic runs), while **Cimri** (`HTTP 403` Cloudflare challenge) and **Sephora Türkiye** (`HTTP 403` Akamai WAF) remained honestly `BLOCKED` without bypass. Browser verification confirmed Turn-1 detection of `Mechanical keyboard under 3000 TL`, visible `Visit Store` / `Compare on Akakçe` links, simplified `Details & sources`, `Show more`, and `/compare` across `Mechanical keyboard` (`30` reviewed) and `Foundation` (`45` reviewed).
- **Update**. Added 9-stage diagnostics, 11 error classifications, URL secret redaction, JS-only shell detection, and strict listing validation (`scraping/diagnostics.py`, wired into `scraping/engine.py`). Upgraded `ScrapingHttpClient` with keep-alive pooling, 3x transient connection retries, and `max_response_bytes=2_500_000`. Restored drifted default SQLite `adapter`/`access_method` values on startup (`scraping/registry.py`) without altering custom sources. Enhanced `GenericAdapter` (JSON-LD `ItemList`/URL-only, `__NEXT_DATA__`, broader HTML cards, Shopify `suggest.json` fallback), `GratisAdapter` (brand-menu navigation, stub removal once enriched), `RossmannAdapter` (`moisturizer`, `face cream`, `shampoo` paths, CDN image extraction), `EveShopAdapter` (extra cosmetics categories, brand-qualified search fallback), and `planner.py` EN→TR cosmetics mappings. Added repeatable live diagnostic runner `scraping/diagnose_live.py`.
- **Fix**. In `research_adapters.py`, stripped trailing budget/feature clauses before checking the 4-word direct-query shortcut so prompts like `"Mechanical keyboard under 3000 TL"` detect `mechanical keyboard` on the first turn while pure modifier replies like `"Wireless under 2000 TL"` stay `"other"`.
- **Verification**. Full backend suite passed (`118/118 OK`), hosted tests passed (`8/8 OK`), frontend `tsc --noEmit && vite build` passed. Live unmocked diagnostics (`diagnose_live.py`) confirmed **5/5 accessible sites** extract real validated products (Akakçe `44/44`, Amazon Türkiye `48/48`, Gratis `1–2` enriched per query incl. Maybelline brand query, Rossmann `12/12` across 4 categories, Eve Shop `10/10` across 3 categories), generic scraping succeeded on Akakçe (`32/32` across 4 categories) and Eve Shop (`10/10` Foundation & Mascara; 3rd consecutive HTML probe hit Shopify `HTTP 429`), dynamic filter discovery on Amazon Türkiye applied `Connectivity=Wireless`, `Switch type=Mechanical`, `Brand=Logitech` and flagged `Color=black` unsupported (`1` matched product), and WAF/CDN-blocked sites (`Cimri`, `Watsons Türkiye`, `Sephora Türkiye`) stopped cleanly on `HTTP 403` without bypass. Browser verification on `http://127.0.0.1:5173/guest` confirmed `"Foundation under 900 TL"` reviewed `121` products (`80` Matches across Akakçe, Amazon.com.tr, Gratis, Rossmann, Eve Shop, Pttavm, Mion) with working `/compare`, and `"Mechanical keyboard under 3000 TL"` reviewed `77` products (`45` Needs checking, `32` Excluded across Akakçe, Amazon.com.tr, Gaming.Gen.TR, Hepsiburada, n11) with zero duplicate assistant messages.
- **Update**. Widened DeciMate research categories beyond the 5-device literal while preserving `ListingCategory` in `listings.py` and `categories` in `frontend/src/research.ts` for Second Hand; preserved `api/hosted.py` HMAC signatures and `classifier.py` validation contracts. Separated clean product search queries from filter criteria in `planner.py`, added dynamic search endpoint and page filter discovery (`scraping/filters.py`), added optional retail metadata fields on `Candidate`/`RawOffer`/`RawProductListing`, and added bilingual cosmetics & peripheral canonical attributes plus explicit title/description extraction (`scraping/attributes.py`, `normalize.py`, `compatibility.py`).
- **Update**. Upgraded `AmazonTrAdapter` with dual official Creators API v1 + robots-compliant public HTML (`/s?k=`, dynamic `#s-refinements` filters, `/dp/<ASIN>` detail specs) modes; widened `GenericAdapter`, `AkakceAdapter`, and `CimriAdapter` to `["*"]`; fixed `ScrapingHttpClient._robots_policy` to report HTTP `401/403` on `/robots.txt` as `AccessRestrictedError` (`stage="robots_check"`) with 1 transient connection retry and a 2.5 MB response cap; added 5 dedicated site-specific cosmetics adapters (`gratis.py`, `rossmann.py`, `eveshop.py`, `watsons.py`, `sephora_tr.py`) and registered all 8 default sources in `scraping/registry.py`.
- **Verification**. Hosted tests (`8/8 OK`), frontend `tsc --noEmit && vite build` passed, and polite live verification against a temporary SQLite DB extracted real products on **5/5 accessible live sites**: Akakçe (`32` listings), Amazon Türkiye (`48` listings, `public_html`), Gratis (`24` listings, `495.0 TL` JSON-LD enriched), Rossmann (`12` listings, `366.9 TL` / `1024.0 TL`), and Eve Shop (`10` listings via Shopify `/search/suggest.json`); Cimri, Watsons Türkiye, and Sephora Türkiye returned `HTTP 403` (`restricted`) and stopped cleanly without bypass.

## 2026-12-19

- Hardened [specification classification](concepts/evidence.md#product-discovery) against malformed model responses and filtered menu links from discovery. Simulated tests covered retry limits, preservation of source evidence and hosted browser calls. Chromium checks covered the [activity warning](concepts/architecture.md#search-activity) at desktop and mobile widths.

- Fixed [brand filtering](concepts/decision-model.md) for explicit single-brand requests and saved catalog results. Repeated price and screen bounds no longer cause duplicate pending checks. Tested brand changes, clearing the restriction and conflicting sources.

- Added [live search activity](concepts/architecture.md#search-activity) to Conversation. Local HTTP tests with delayed simulated sources checked streaming before completion. Browser checks covered progress, resuming a local job, collapse and narrow screens.

- Simplified [product cards](../DESIGN.md#application) in results and the shortlist. Grouped checks and sources in a disclosure and distinguished matches from saved products. Chromium checks used simulated candidate data and action handlers at four widths.

- Replaced the shopping summary with [plain search details](../DESIGN.md#application). Matching budget and screen limits appear once. The display leaves the underlying brief and scoring rules unchanged.

- Kept [sidebar icons](../DESIGN.md#workspace-theme) stationary when switching between Research and Second Hand. The history list retains its transition.

## 2026-12-17

- Added hosted Tavily fallback after empty scraping runs, indexed grounded web excerpts for stateless RAG continuation, and indexed local second-hand asking prices and seller statements within the buyer's research. The deployed fallback requires `DECIMATE_TAVILY_API_KEY` in the Vercel environment.
- Added shared owner-scoped passage retrieval for search, review preference analysis, price and screen specialists, connected shopping chat and decision explanation. Linked unverified numeric observations to passages and validated model citation IDs. A six-question synthetic offer/specification benchmark and API integration tests cover the new path.
- Product discovery now extracts model-scoped `Product.review` and `reviewBody` entries from configured source detail pages, preserves review URLs or stable product-page fragments, and indexes them as live RAG passages. The Şikayetvar adapter was removed. Backend and frontend tests cover this path.

## 2026-12-16

- Enabled [hosted model sessions](concepts/model-sessions.md#hosted-workspace) for cloud BYOK, browser loopback, discovery, agent activity and photo analysis. Automated tests used simulated providers and product sources.

- Connected GitHub to Vercel for the [install-free demo](../README.md). Reused the Python comparison logic and kept demo storage separate from the local application.

- Added [workspace transitions](../DESIGN.md#workspace-theme) for shopping, selling and model settings, plus motion for the existing account menu and selection controls. Chromium checks covered normal and reduced motion, quick navigation, keyboard dismissal, draft retention and sign-out.

- Added [image capability checks](concepts/model-sessions.md#photo-model-selection), optional separate vision sessions, manual listing controls and VisionAgent timing for Second Hand. Automated browser checks used a local provider simulator.

- Removed the research mode badge from the workspace header and softened the slide between Research and Second Hand.

- Unified Research and Second Hand navigation, animated mode and history changes, and added a separate [listing library](concepts/evidence.md#second-hand-offers) with shortlist comparison.

## 2026-12-15

- Restored the exclusion of sellers' own listings from purchase recommendations, including saved searches. Sellers retain access through Second Hand and My Listings.

- Made the results source selector available for every confirmed search. Switching sources persists the filter and can retrieve newly published listings, including the shopper's own labeled offers.

- Extended Turkish and English source handling to purchase intent, inclusion and exclusion. Connected models can return a structured source choice in the existing reply.

- Fixed English requests such as “can you look for second hand options” so they search listings and preserve the budget. “Also” keeps store results visible.

- Separated Second Hand navigation from chat, let scroll input continue to the page at panel boundaries, and added source and cancellation commands. Foreign budgets use dated ECB reference rates for TRY comparisons.

- Added a [VS Code launch configuration](../README.md#vs-code) with a single Run Without Debugging entry. It checks the API through Vite before opening the browser.

- Added [second-hand offers](concepts/evidence.md#second-hand-offers) to discovery and shopping chat with reviewed photo drafts, seller-controlled publication and withdrawal. Recorded [automated checks](concepts/resale-check.md).
- Documented the shared black and bronze [theme](../DESIGN.md) and added three project UI skills for targeted fixes, visual reviews and interaction alternatives.

## 2026-12-06

- **Update**. Styled workspace option menus, page actions, and key evidence disclosures consistently across the app.

- **Update**. Reworked Model Settings with Local and Cloud choices, live model discovery, and reusable account preset cards.

- **Update**. Shopping chat shows sent messages immediately, displays a typing indicator during model replies, and restores the draft if the send fails.

- **Update**. Connected shopping chat can delegate evidence checks to LangGraph and save shortlist or final selection actions.

- **Fix**. Check the active model session on every conversation message and allow connected-model chat before brief confirmation.

- **Fix**. Recognized explicit unlimited budgets and OLED requirements. Used saved Decision Support results to answer recommendation questions in automated research.

- **Fix**. Aligned compact sidebar controls and placed Model settings in the shared workspace shell.

- **Update**. Moved model connection controls to **Model settings** in the sidebar. Guests can manage a session and signed-in users can save private presets.

- **Verification**. Exercised all research stages in one model-connected API scenario with simulated source and model responses. Connected the read-only LangGraph recommendation and trade-offs to shopping replies.

- **Fix**. Route shopping questions in saved demo conversations to the connected model. Use recent messages and product evidence for advice while preserving research and requirements.

- Feature Comparison now loads preference analysis automatically when compared products have review records.

- Added Şikayetvar model-page complaint retrieval to the source registry and discovery handoff. A live check on Onvo 55VQ90F3UA retrieved three matching complaint pages in four requests. The provider describes brand-scoped access in its [API Plus documentation](https://doc.sikayetplus.com/).

- Added user experience findings to Feature Comparison and indexed document counts to the administrator research audit.

- Recorded a [comparison follow-up proposal](roadmap.md#product-comparison) for preference findings and their review citations.

- Connected the default experiences specialist to preference retrieval and browser model sessions. Documented the scraper handoff and measured the expanded Turkish retrieval corpus in the [retrieval playbook](playbooks/semantic-retrieval.md).

- Integrated scoped passage retrieval, manual review-page intake and cited review synthesis with the scraping workspace. SQLite preserves research creation times and imports earlier source tables on first RAG initialization.

## 2026-12-06

- **Update**. Added `gemini-3.5-flash-lite` to Gemini suggestions and defaults, fixed Gemini `CLOUD_ENDPOINTS["gemini"]` to include `/v1beta` (preventing LiteLLM from hitting `/models/...` without `/v1beta`), normalized `models/` prefix on Gemini model IDs, handled Gemini's HTTP 400 invalid-key responses as `ModelKeyRejected`, and increased connection test `max_tokens` to 256.
- **Update**. Recorded redacted outbound HTTP requests (`method`, target `url`, sanitized `headers`, and JSON `body`) for `Model connected` and `Model connection tested` events in the Admin Activity log (`activity.http_request` and `AdminActivity.tsx` disclosure), keeping API keys redacted as `[REDACTED]`.
- **Update**. Made `Model ID` optional across AI connections and saved presets (`Model ID (optional)` in UI): cloud providers apply sensible per-provider defaults (`mistral-small-latest`, `gpt-4o-mini`, `claude-sonnet-4-20250514`, `gemini-2.5-flash`, `openrouter/auto`) and local endpoints query `/v1/models` automatically with a `"default"` fallback.
- **Update**. Added Mistral AI (`https://api.mistral.ai/v1`) across the existing model-connection config, gateway (`litellm` + HTTP 429 rate-limit handling), session status (`has_api_key` boolean without exposing secrets), `POST /api/agent-model/session/test`, `POST /api/agent-model/profiles/remove`, and shared UI (`ModelConnectionPanel`). Stabilized Admin Web Scraping Management UI by replacing flex-row `.admin-list li` card containers with `.scraping-card-list` / `.scraping-card`, adding isolated per-source testing states (`idle`, `testing`, `successful`, `failed`, `temporarily_unavailable`, `access_restricted`), collapsing untrusted diagnostic payloads/long URLs inside `<details>`, and distinguishing `temporarily_unavailable` (`429`/`503`) and Amazon HTML bot-check markers.
- **Verification**. Live browser checks on desktop (`1280x800`) and mobile (`375x812`) verified zero horizontal overflow, clean Amazon Türkiye testing layout with horizontal headings and wrapped diagnostics, Akakçe (`HTTP 200`, 32 listings) and Cimri (`HTTP 403` restricted) isolation, edit/toggle/reload persistence, and Mistral AI preset/rejection handling without key echoes.
- **Update**. Implemented automated multi-source product discovery (`decimate_api/scraping/`) with category-aware query planning, `robots.txt` parser, per-host rate limiter, SSRF guard, adapters for Akakçe, Cimri, Amazon Türkiye (official Creators API v1), and extensible schema.org/HTML stores, multilingual Turkish/English attribute normalization, Pydantic-validated AI label classification (`inferred` verification), cross-source matching with variant guards and conflict flags, Pending evidence submission/recheck, side-by-side Feature Comparison (`/compare`), and Admin Web Scraping Management & structured Agent Execution Trace views inside `/admin`.
- **Verification**. Automated backend `unittest` suite (offline mocked HTTP/Creators API tests plus existing suite) and `tsc --noEmit && vite build` passed. A polite one-shot live availability check against a temporary database confirmed `akakce` operational (`HTTP 200`, `32` listings extracted for `television`), `cimri` restricted (`HTTP 403` verification challenge; stopped without bypass), and `amazon_tr` awaiting operator Creators API environment credentials (`credentials_required`).

## 2026-12-03

- **Update**. Added a split research workspace, editable needs, and in-chat revisions. The agent captures optional specifications and intended uses without asking for every field. Evidence checks distinguish explicit requirements from preferences and preserve shortlist decisions during changes.

- **Update**. Distinguished minimum prices, ceilings and targets in Needs Analysis. Replaced the customer brief editor with conversational clarification and grouped results.

- **Update**. Added administrator-owned test runs with extraction snapshots, product descriptions and compatibility evidence. Kept removing a shortlist entry separate from hiding a result.

- **Update**. Continued shopping conversations straight to product options and added a saved shortlist with comparison, dismissal, and restore actions.

- **Update**. Added one-time local administrator setup, account and session controls, operational summaries, and a filterable activity log with CSV export.

- **Update**. Added the local administrator workspace for decision checks, research audits and account access.

- **Update**. Added persistent needs replies, a single shopping conversation, and automatic product discovery after brief confirmation.

- **Update**. Moved workspace account access to the lower-left and condensed the desktop research navigation into an icon rail with a labeled History action and an expanded view for the saved library.

- **Update**. Added an opening-screen example brief that updates when visitors try the television or laptop request, with motion tied to the selection.

- **Update**. Refreshed the research workspace with a purchase composer, segmented stages, a collapsible mobile research library, and a high-contrast decision canvas. The phone layout prioritizes the product list and selected evidence, with a sticky stage bar and larger controls. Translucent controls sit over warm reading surfaces, and the map highlights the connection to the selected product. See the [design guidance](../DESIGN.md).
- **Update**. Connected Decision analysis to optional research specialists, revision-checked evidence persistence, and an explanation of the same report. Tested the [adapter handoff](playbooks/mert-agent-workflow.md) with local callbacks.
- **Verification**. A local browser smoke test displayed a cited review and an eligible TV after its price was collected from a test callback. The TV remained eligible after reload.
- **Update**. Added dedicated sign-in and registration screens, with an explicit guest workspace entry.
- **Update**. Added local sign-in and account-scoped research and connection settings. Existing research remains available in the guest workspace.
- **Verification**. Ran brief drafting, candidate extraction, compatibility checks and the decision explanation against local oMLX with two synthetic excerpts. [Model sessions](concepts/model-sessions.md)

## 2026-12-01

- **Update**. Added the [agent workflow and team handoffs](playbooks/mert-agent-workflow.md). The compatibility evaluator also serves the existing Python decision rules.
- **Update**. Connected the agent report to Decision and added optional cloud BYOK and local model sessions. Verified the local OpenAI-compatible HTTP path and the cloud adapter contract.
- **Fix**. Preserved the original Host through Vite so browser-origin model requests pass the same-origin check.
- **Update**. Connected model research to brief drafting, source extraction and the decision explanation. Added local presets for endpoint and model settings while keeping API keys in session memory.

## 2026-11-28

- **Update**. Established the [v0.1 prototype plan](playbooks/prototype-v0-1.md) and verified the local demo from brief confirmation through saved decision history.
- **Update**. Preserved the v0.1 demo as a standalone Barebones snapshot for comparison with the main workspace.
- **Update**. Added the themed research workspace, side-by-side comparison, history filters, decision summary, and manual candidate evidence.

## 2026-11-26

- **Creation**. Established the proposal-backed [DeciMate OKF bundle](index.md), including scope, roadmap, workstreams, technical concepts, and demo checks.
- **Update**. Added the shared design workflow and pinned Hallmark and Impeccable for the team.
- **Update**. Added the local React and FastAPI scaffold and its API health check.
