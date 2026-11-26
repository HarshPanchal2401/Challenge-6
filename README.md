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
| Persistence | Local-first: the profile lives in the browser (localStorage behind a small store interface, swappable for IndexedDB). No login |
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
cp .env.example .env         # then paste your GROQ_API_KEY (optional)
uv run clearair-dev          # http://127.0.0.1:8000
```

### Run with real AI (Gemini or Groq)

**Gemini (default in `.env.example`):**

1. Create an API key at <https://aistudio.google.com/apikey>.
2. In `.env`, set `GEMINI_API_KEY=...` (`AI_PROVIDER=gemini`, `MOCK_AI=false` and
   `GEMINI_MODEL_MAIN=gemini-3.5-flash-lite` are already set), then restart the server.

ClearAir calls Gemini's OpenAI-compatible endpoint with `httpx` (no extra SDK).

**Groq:** set `AI_PROVIDER=groq` and `GROQ_API_KEY=...`. Check
<https://console.groq.com/docs/models> and update `GROQ_MODEL_MAIN` / `GROQ_MODEL_FAST` if retired.

`GET /api/health` reports `"ai_mode": "gemini"`, `"groq"` or `"mock"`.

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

Tests never touch the network. Open-Meteo responses for Delhi and Kraków are recorded in
`tests/fixtures/openmeteo/` and served by a fake transport (`tests/fakes.py`). For browser
tests, run `uv run playwright install chromium` once.

### API

| Endpoint | Returns |
|---|---|
| `GET /api/air-quality?lat=&lon=` | Current US/EU/India indices, dominant pollutant, headline, best windows, 48-hour chart series |
| `GET /api/geocode?q=&lang=` | City search results (Open-Meteo geocoding, cached for a week) |
| `GET /api/health` | Version and AI mode |
| `POST /fragments/{plan,hacks,alternatives,chat,impact}` | Server-rendered HTML for the pages above (profile in the JSON body) |

## Environment variables

See [`.env.example`](.env.example). All variables are optional for local development.

| Variable | Purpose |
|---|---|
| `AI_PROVIDER` | `gemini` or `groq` |
| `GEMINI_API_KEY` | Gemini API key (server-side only, never sent to the browser) |
| `GEMINI_MODEL_MAIN` / `_FAST` | Gemini models, e.g. `gemini-3.5-flash-lite` (fast is optional) |
| `GEMINI_REASONING_EFFORT` | Thinking level, e.g. `low` for faster replies |
| `GROQ_API_KEY` | Groq API key (server-side only, never sent to the browser) |
| `GROQ_MODEL_MAIN` | Large, tool-capable model for plans, hacks, alternatives and chat |
| `GROQ_MODEL_FAST` | Small model for headlines and short explanations |
| `MOCK_AI` | `true` never calls the AI (basic rule-based answers) |
| `GROQ_REASONING_EFFORT` | `low` for reasoning models such as gpt-oss (faster replies); leave empty for others |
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
  air/                 Open-Meteo clients, AQI conversion, best windows, summary, service
  cache.py             in-memory LRU / Upstash Redis, stale-while-error fetching
  location.py          saved-location cookie (rounded), Vercel IP suggestion, redirect safety
  impact/              deterministic impact engine with cited factors                      (Phase 3)
  health/              AQI bands and sensitive-group guidance                              (Phase 3)
  static/js/profile.js browser profile store (interface + localStorage implementation)
tests/
```

## Air-quality data and AQI method

Data comes from Open-Meteo (CAMS air-quality forecast plus a weather forecast), fetched
server-side and cached for 30 minutes per 0.1° grid cell (about 11 km). If a refresh fails, the
last forecast (up to 6 hours old) is shown with a notice instead of an error.

| Index | How ClearAir computes it | Source |
|---|---|---|
| **US AQI** (headline number) | PM2.5 and PM10 use the EPA **NowCast** (12-hour weighted average) with the **2024 PM breakpoints**. Gases use Open-Meteo's sub-indices. The overall value is the highest sub-index, and that pollutant is "dominant". | EPA *Technical Assistance Document for the Reporting of Daily Air Quality* (Table 6, Equation 1, NowCast); EPA PM AQI fact sheet (Feb 2024) |
| **European AQI** | Open-Meteo's `european_aqi` (EEA bands revised in 2024, hourly concentrations). Our own converter reproduces it exactly and is used as the fallback. | [Open-Meteo air-quality docs](https://open-meteo.com/en/docs/air-quality-api) |
| **India NAQI** | PM-based: 24-hour PM2.5 and PM10 means (at least 16 hours of data). Above the top published breakpoint it is shown as "401+", because CPCB publishes no upper bound. | CPCB (2014) via the Government of India IES Arthapedia "National Air Quality Index" |

The converters in `clearair/air/aqi_convert.py` are tested against EPA's and CPCB's worked
examples, every category boundary, and Open-Meteo's own index values. Two cross-checks run over
every hour of the recorded Delhi and Kraków forecasts: the European AQI matches exactly, and the
US 24-hour PM2.5 sub-index matches within ±1.

**Best windows** (`clearair/air/best_windows.py`):
- **Outdoors:** the 2-hour daytime block with the lowest PM2.5 for each day.
- **Airing out:** suggested only when outdoor PM2.5 is at least 20% below the estimated indoor
  level of a closed home (infiltration factor 0.6, cited in `clearair/impact/factors.py`) and there
  is at least a light breeze.

Thresholds marked "heuristic" in the code only choose wording and timing; they never produce a
number shown to users.

**Location privacy:** the chosen location is rounded to 0.1° and stored in a first-party,
HttpOnly cookie. On Vercel, the landing page can *suggest* a city from Vercel's IP-geolocation
headers, but nothing is saved until the user confirms it.

> **Open-Meteo terms:** the free API is for **non-commercial use**, with a daily call limit
> (see [open-meteo.com/en/terms](https://open-meteo.com/en/terms) for current figures), and
> requires attribution to Open-Meteo and CAMS, which is shown in the footer. A commercial deployment
> needs an Open-Meteo API subscription.

## Impact engine (facts in code, explanation by AI)

`clearair/impact/` computes every number the app shows; the LLM only explains it.

- **`factors.py`**: each constant is a `Factor` with low/central/high, a unit, a `source` and an
  uncertainty `note`. Values were read from primary documents: UK DESNZ 2025 conversion factors,
  EMEP/EEA 2023 guidebook (exhaust, wear, small combustion), IPCC 2006 and AR6, India GHG Program
  (2015), Ember (17 Nov 2026), NASEM 2024 and a 2026 NCCEH review (indoor/outdoor ratios), Goel
  et al. 2015 (Delhi commute exposure), Shupler et al. 2018 (kitchen air), US DOE, ENERGY STAR,
  Akagi 2011 and US EPA AP-42 (open burning).
- **`exposure.py`**: exposure = Σ(hours in a microenvironment × outdoor PM2.5 × its ratio). The
  suggested-vs-current difference is evaluated at the low, central and high ratio and reported
  as a range.
- **`emissions.py` / `scenarios.py`**: CO2e and PM2.5 for commutes, heating, cooking and open
  burning, and scenarios that return `ImpactEstimate` objects with stable ids, assumptions and
  sources.
- **`purifier.py`**: required CADR for 4-5 air changes per hour.

Deliberate honesty choices:
- Anything without a verified source is **absent, not guessed** (e.g. auto-rickshaw PM2.5).
- Wood's biogenic CO2 isn't counted (IPCC convention) and the estimate says so.
- Smoke breathed *indoors* from heating isn't counted in outdoor emissions, and the estimate says so.
- Where a switch trades one harm for another (wood to electric on a coal-heavy grid: less smoke,
  more CO2e) both numbers are shown.
- Ranges reflect emission-factor uncertainty only; household energy use is an input.
- ClearAir's own defaults (heater size, hours, travel speeds) live under "ClearAir assumptions" in
  `factors.py`, are labelled as assumptions, and mark the estimate low confidence.

`health/` holds EPA's cautionary statements by AQI category, WHO 2021 guideline values and the
rule-based quick answers (mask, ventilate, kids' play). `ai/fallback.py` builds a full plan, hacks
and alternatives from these, in the same schemas the LLM will use.

## Using the app

| Section (left menu on the web) | What it does |
|---|---|
| **Today** | The air right now (colour-coded), quick answers (go outside? open windows? mask?), the cleanest hours as bars, 3 things to do today, and the 48-hour PM2.5 chart. **My day** (hour by hour, today or tomorrow) opens from here |
| **Home air** | Fixes for cleaner indoor air in Free / Low cost / Bigger investment tabs, each with "I did this today" |
| **Greener choices** | A "What if I took the metro?" calculator (numbers from the impact engine, for your saved commute or a labelled example) and swaps that fit your home |
| **My impact** | This week: things done, cleaner-air actions, CO2 avoided, a per-day chart, a streak and the log, all on your device |
| **Community** | Toolkits to copy or save: a family smog guide with today's cleanest window for your city, a walking-bus sign-up, a school checklist and a letter about rubbish burning |
| **My family & settings** | Who lives here, health conditions, heating, purifier, commute, location, theme, and "clear all my data" |
| **Ask ClearAir** | A floating chat on every page (and `/chat`), with starter questions for the page you are on |

## How the AI is used (and kept honest)

1. The browser sends the saved household profile to `POST /fragments/{plan|hacks|alternatives}`.
   Only the server talks to Groq; `GROQ_API_KEY` never reaches the client (a test scans the JS).
2. The server computes every number (AQI, windows, impact estimates) in code.
3. The prompt contains only `Profile.ai_context()` (counts and condition flags, no names) plus those
   pre-computed facts. The model must return JSON matching the Pydantic schemas in `ai/schemas.py`
   and may only *reference* impact estimates by id; unknown ids are dropped.
4. Failure chain: 429 -> retry once -> other model -> rule-based planner (with an "AI suggestions are
   busy" banner). Invalid JSON/schema -> retry once with the error appended -> rule-based planner.
5. **Chat** (`POST /fragments/chat`) is different: it sends the last 12 turns of the conversation
   plus a LIVE DATA block (city, current pollutants, a 48-hour PM2.5 outlook, best times, health
   guidance for the current band, impact estimates) as the system prompt, and streams plain text.
   The model is told to use only those numbers. Failure chain: main model -> fast model -> rules.
   Replies are rendered with `textContent`; the conversation lives in the tab's `sessionStorage`.
6. Results are cached for an hour per (profile flags, day, AQI bucket), and each client IP is limited
   to 20 AI requests per 10 minutes.

Groq's Llama 3.x models were deprecated for the free tier in 2026, so `.env.example` points at
`openai/gpt-oss-120b` and `openai/gpt-oss-20b`. Model names live only in `.env`. ClearAir asks for
JSON mode and validates with Pydantic, so any chat model that can return JSON works.

**Basic mode:** with `MOCK_AI=true` or no key, no AI calls are made and the rule-based
planner answers (still from the live forecast), so the whole app is usable offline. Tests use `MockProvider` and scripted fakes.

## Deployment (Vercel free tier)

1. Push the repo to GitHub and import it in Vercel (Python runtime; the entry point is `clearair.main:app`
   via an `api/index.py` shim: `from clearair.main import app`).
2. Set `GROQ_API_KEY`, `GROQ_MODEL_MAIN`, `GROQ_MODEL_FAST` and `MOCK_AI=false` in Project Settings.
3. Optional: add Upstash Redis (free tier) and set `UPSTASH_REDIS_REST_URL/_TOKEN` so the cache and
   forecasts are shared between serverless instances.
4. The compiled CSS is committed, so no build step is needed.

> Not yet deployed or load-tested on Vercel: treat step 1 as a starting point and verify.

## Swapping the LLM provider

All AI calls go through the `LLMProvider` protocol in `clearair/ai/provider.py`:

```python
class LLMProvider(Protocol):
    name: str

    async def complete_json(self, *, kind, tier, system, user) -> str: ...
```

Implement it (see `ai/providers/groq.py`; map the provider's rate-limit error to `RateLimited`), then
return it from `provider_for()` in `ai/service.py`. Pages, caching, validation and fallbacks are unchanged.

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
