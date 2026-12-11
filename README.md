# Zesto review insights

A dashboard that tells a product manager what customers talk about in app-store reviews, how they feel about each topic, and which reviews are behind every number.

## How to run it

```bash
cp .env.example .env     # put ONE key in .env: OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY or GROQ_API_KEY
docker compose up --build
# UI  http://localhost:${WEB_PORT:-3000}    API  http://localhost:${API_PORT:-8000}/api/health
```

Differences from the starter:
- There is a **`worker` container** (same image as the backend, `python manage.py run_worker`) that runs theme-finding. It starts once the backend is healthy, so migrations have already run.
- **Any one of the four standard keys works.** The app uses the first key it finds. `LLM_PROVIDER`, `LLM_MODEL` and `LLM_BASE_URL` are optional overrides (defaults are listed in `.env.example`).
- With no key, the app still starts: import works, the UI shows a "No AI key configured" banner, and the export returns `503`.
- Tests: `docker compose exec backend python manage.py test reviews` (17 tests, the LLM is faked).

## Product

- **User:** Priya, the PM. **Decision it helps with:** what to fix next, and whether last month's fix worked.
- **Main view:** themes sorted by number of complaints. Each row has a negative/positive split and a sparkline of complaints per month. Expand a theme to see its sub-themes, or click any row to read the reviews behind it (with sentiment tabs and text search). Filters for city, platform, month and rating apply to everything on the page.
- **Feature I chose: "What changed this month".** It compares the latest month with the one before, using the *share* of reviews that complain about each theme (so a busier month doesn't look like a new problem). Click a theme to read the reviews. I picked it because Priya reads reviews every week to spot new problems and to check whether fixes landed. A static total can't show her either of those.
- **Bonus:** `POST /api/ask`. The LLM only turns the question into a query plan (filters plus a group-by). The ORM computes the numbers. If the LLM's wording contains any number the database didn't produce, the answer falls back to a plain template. Evidence reviews open in the review panel.
- **Left out on purpose:** user accounts, editing or correcting labels in the UI, re-running analysis on old reviews, and charts beyond the sparkline (a table with bars answers "what's worst" faster).

## Architecture

**Data model** (`backend/reviews/models.py`): `ImportBatch` (one upload and its job status) → `Review` (as imported, plus an `analyzed` flag). `Theme` → `SubTheme` hold the taxonomy the LLM found. `Theme.emerging` marks topics added after the first pass. `Mention(review, sub_theme, sentiment)` links them, so a review can have many mentions. If a review was analysed and has no mentions, it is `NONE`. Counts are per (review, theme). When one review has mixed sentiment inside a single theme, negative wins.

**Theme-finding runs in the background worker, not in the request.** `POST /api/import` only validates and stores the rows, queues a batch and returns `202` at once. Labelling 300 to 1,000 reviews takes minutes, would time out a request, and would die on a dev-server reload. Pipeline (`pipeline.py`):
1. **Discover:** the LLM reads all the reviews (or about 15k tokens of them) and proposes 5 to 12 themes with sub-themes. Nothing is hard-coded. Later imports *extend* the list.
2. **Classify:** batches of 20 reviews, 4 calls in parallel, against that list. The LLM returns `(theme, sub_theme, sentiment)` triples and may invent a new theme if nothing fits, which is stored as `emerging`. Reviews the model skips are retried. Obvious junk (`.`, `👍`) is marked `NONE` without an LLM call.
3. Sub-themes that no review uses are dropped.

**Endpoints:** `GET /api/health`, `POST /api/import`, `GET /api/export/labels.csv` (`202` while working, `503` with no key or after a failure, then `200` CSV), `POST /api/ask`. The UI also uses `GET /api/status` (progress and LLM info), `/api/filters`, `/api/themes` (taxonomy with counts), `/api/trends` (per month and "what changed"), `/api/reviews` (drill-down, paginated) and `POST /api/batches/<id>/retry`.

**Frontend:** React (Vite), no UI libraries. `App.jsx` holds the filter and selection state, and each panel is a component in `src/components/`. The page polls `/api/status` while the worker is busy, so numbers fill in live.

## How well it works

`python3 check_labels.py my_labels.csv` on `data/reviews.csv`, with **Groq `openai/gpt-oss-120b`** (free tier, 300 reviews in about 5 to 7 minutes). Best run:

```
theme precision 0.95  recall 0.93  F1 0.94
sentiment accuracy 1.00 on 410 shared (review, theme) pairs
```

Across three full runs, F1 was **0.92 to 0.94** and sentiment accuracy was always 1.00. The prompts were tuned slightly between runs (see below). Most of the variance comes from the theme list the LLM proposes, which changes a little from run to run. With the smaller `openai/gpt-oss-20b`, F1 drops to 0.79, mainly because it leaves more reviews unlabelled, so use the 120b model.

Two cases it gets wrong:
- **Fees grouped with payments.** In one run the LLM made a single "Payments & Fees" theme, so delivery-fee complaints (which are *Pricing* in the gold labels) landed next to payment failures. *Improved:* the theme-discovery prompt now says to keep "how much it costs" apart from "how paying works". In the next run Pricing and Payments came out as separate themes. Unknown themes whose sub-theme already exists (e.g. "Food Quantity / Portion Size") are now merged into it, so there are no tiny duplicate themes.
- **Passing positive remarks inside a complaint get dropped.** VAL-00099: "...the rider was very polite ... all items delivered correctly including the add-ons..." gets Delivery and Fees but misses the positive *Order Accuracy* label. Adding a prompt rule for "things that went right" fixed most of these (Order Accuracy F1 went from 0.74 to 0.88), but not all. Next step: smaller batches, or a second "did I miss anything?" pass, which costs more tokens.

Groq's free tier allows only ~8k tokens per minute and 200k per day (about 4 full runs of 300 reviews), so on Groq the app sends a smaller discovery sample and one call at a time (`PROVIDER_LIMITS` in `llm.py`; override with `LLM_DISCOVERY_CHARS`, `LLM_BATCH_SIZE`, `LLM_PARALLEL_CALLS`). Other providers run 4 calls in parallel.

## AI tools

- **Claude (Claude Code, Opus model):** generated most of the code (Django models, import, LLM pipeline and worker, API, React components, tests) and the first draft of this README. It also ran the accuracy checks and tuned the prompts against `check_labels.py`. I reviewed the code, ran the app, and made the product decisions (the "What changed" feature, the layout).

## What I'd do next with another day

- Run against a labelled set after every prompt change, and keep the prompts versioned next to their scores.
- Let Priya merge or rename themes and correct a label, and feed those corrections back into the prompt as examples.
- Embedding-based clustering to check the LLM's taxonomy and catch rare topics in large imports.
- Weekly email digest of "what changed", and export of a theme's reviews to CSV.
