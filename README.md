# ClearAir

**A calm, practical GenAI assistant for families navigating winter smog and urban air pollution.**

ClearAir combines live air-quality forecasts with a household profile to produce low-emission daily
routines, budget-tiered indoor-air fixes, realistic sustainable alternatives, and clear impact
estimates for each suggestion. It is built for parents, caregivers, schools and community groups in
cities with severe winter smog (Delhi, Lahore, Beijing, Kraków, Sarajevo, Ulaanbaatar, Salt Lake City,
Kathmandu and others).

> **Core rule: facts in code, explanation by AI.** Health thresholds, emission factors and every
> impact number come from a deterministic, cited impact engine. The LLM only explains those numbers
> in plain language. It never invents them.

ClearAir runs entirely on free tiers: [Groq](https://console.groq.com) (LLM), [Open-Meteo](https://open-meteo.com)
(air quality, weather, geocoding) and Vercel (hosting).

---

## Tech stack

| Concern | Choice |
|---|---|
| Web framework | [FastAPI](https://fastapi.tiangolo.com) with server-rendered [Jinja2](https://jinja.palletsprojects.com) templates |
| Interactivity | Vanilla JS today. [HTMX](https://htmx.org) and [Alpine.js](https://alpinejs.dev) will be added where needed (minimal JS, fast on 3G) |
| Styling | [Tailwind CSS v4](https://tailwindcss.com), compiled with the standalone binary via `pytailwindcss` (no Node.js needed) |
| UI components | shadcn-style Jinja macros (`templates/components/ui.html`) and inline [Lucide](https://lucide.dev) SVG icons |
| AI | [Groq](https://console.groq.com/docs) through the official `groq` Python SDK, server-side only |
| Validation | [Pydantic v2](https://docs.pydantic.dev) for API inputs and LLM structured outputs |
| Persistence | Local-first: profile and plans live in the browser (IndexedDB). No login |
| Caching | In-memory LRU, or [Upstash Redis](https://upstash.com) (free tier) when configured |
| i18n | JSON message catalogs: English, then Hindi, Urdu (RTL), Simplified Chinese, Polish |
| Quality | `ruff` (lint + format), `mypy --strict`, `pytest` + coverage, Playwright for end-to-end tests |
| Packaging | [uv](https://docs.astral.sh/uv/) |

## Getting started

### Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)

### Run locally (mock AI, no API key needed)

```bash
uv sync                      # create .venv and install everything
cp .env.example .env         # MOCK_AI=true by default
uv run clearair-dev          # http://127.0.0.1:8000
```

### Run with real AI (Groq free tier)

1. Create a free API key at <https://console.groq.com/keys>.
2. In `.env`, set `GROQ_API_KEY=...` and `MOCK_AI=false`.
3. Check <https://console.groq.com/docs/models> and update `GROQ_MODEL_MAIN` / `GROQ_MODEL_FAST`
   if the defaults have been retired.

`GET /api/health` reports `"ai_mode": "groq"` or `"mock"`.

### Styles

The compiled stylesheet (`src/clearair/static/css/app.css`) is committed, so the app runs without a
CSS build. Rebuild it after changing templates or `input.css`:

```bash
uv run clearair-css           # one-off minified build
uv run clearair-css --watch   # rebuild on change while developing
```

The first run downloads the pinned Tailwind standalone binary (no Node.js needed).

### Checks

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

## Environment variables

See [`.env.example`](.env.example). All variables are optional for local development.

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Groq API key (server-side only, never sent to the browser) |
| `GROQ_MODEL_MAIN` | Large, tool-capable model for plans, hacks, alternatives and chat |
| `GROQ_MODEL_FAST` | Small model for headlines and short explanations |
| `MOCK_AI` | `true` uses fixture responses with no API calls |
| `OPENAQ_API_KEY` | Optional: nearby ground-station readings |
| `UPSTASH_REDIS_REST_URL` / `_TOKEN` | Optional: shared cache in deployment |
| `FEATURE_COMMUNITY` | Enables the `/community` section (phase 2) |
| `DEBUG` | Enables `/api/docs` |

## Project structure

```
src/clearair/
  main.py              FastAPI app factory, middleware, static files
  config.py            Settings (env vars)
  cli.py               `clearair-dev` and `clearair-css` entry points
  routes/              pages.py (HTML) and api.py (JSON)
  ui/                  templating, icons, navigation registry
  templates/           base layout, partials (header/footer/emergency), components, pages
  static/              css (Tailwind source + build), js, icons
  messages/            i18n catalogs (en.json, ...)
  i18n/                catalog loader, locale resolution, RTL support
  ai/                  LLM provider abstraction, Groq + mock, prompts, schemas, fallback   (Phase 5)
  air/                 Open-Meteo clients, AQI conversion, best windows                    (Phase 2)
  impact/              deterministic impact engine with cited factors                      (Phase 3)
  health/              AQI bands and sensitive-group guidance                              (Phase 3)
  storage/             persistence interfaces (local-first; Supabase-ready)                (Phase 4)
tests/
```

## Deployment (Vercel free tier)

_To be documented once the app is feature-complete._ FastAPI runs on Vercel's Python runtime.

## Swapping the LLM provider

_To be documented in Phase 5._ All AI calls go through a small `LLMProvider` interface
(`clearair/ai/provider.py`), so Groq can be replaced (OpenRouter, Gemini, Claude) without touching pages.

## Privacy

- No account. Your household profile stays on your device.
- AI requests include only health-condition flags and household counts, never names.
- Clear all local data from Settings at any time.

## Health disclaimer

ClearAir provides general information about air pollution, not medical advice. In an emergency
(chest pain, severe breathlessness, bluish lips), seek medical care immediately.

## Credits

Air-quality, weather and geocoding data from [Open-Meteo](https://open-meteo.com) (CC BY 4.0).
Icons from [Lucide](https://lucide.dev) (ISC).
