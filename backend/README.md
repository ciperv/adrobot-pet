# Keitaro Wrapper — Backend

FastAPI + async SQLAlchemy 2.0 + Alembic service that wraps the Keitaro Admin
API v1 (campaign creation + reference-dictionary proxy with a 60s TTL cache).

## Layout

```
backend/
  app/
    main.py              # FastAPI app factory + lifespan (Keitaro client, cache)
    core/config.py       # pydantic-settings (reads .env / environment)
    core/database.py     # async engine, async_sessionmaker, get_db dependency
    models/              # Campaign, Stream, StreamOffer (Base in base.py)
    schemas/             # Pydantic v2 request/response models
    api/v1/              # routers: health, keitaro, campaigns, streams (Module 2)
    services/            # KeitaroClient, TTLCache, campaign_service (Module 1),
                         #   share_calculator (pure weight math), editor_service (Module 2)
  tests/                 # pytest unit tests (share_calculator)
  alembic/               # async env.py + versions/0001_initial.py
  alembic.ini
  pytest.ini
  Dockerfile
  requirements.txt
```

## Configuration

All settings come from environment variables (or a local `.env`):

| Variable | Purpose |
| --- | --- |
| `KEITARO_API_URL` | Base URL including `/admin_api/v1`. |
| `KEITARO_API_KEY` | Admin API key (stored as `SecretStr`, never logged). |
| `DATABASE_URL` | `postgresql+asyncpg://...` DSN. |
| `BACKEND_CORS_ORIGINS` | Comma-separated allowed browser origins. |

## Running with Docker (recommended)

From the repository root:

```sh
docker compose up --build
```

The `backend` service waits for a healthy `db`, runs `alembic upgrade head`,
then starts `uvicorn` on port `8000`.

## Running migrations manually

Inside the backend container (or a local venv with `DATABASE_URL` set):

```sh
alembic upgrade head          # apply migrations
alembic downgrade base        # revert everything
alembic revision --autogenerate -m "message"   # create a new revision
```

## Running tests

From the `backend/` directory (with the backend dependencies installed):

```sh
pytest
```

The suite covers the pure weight-math in `app/services/share_calculator.py`
(basic 100 split, pinned fixed, rounding remainder on the last unpinned offer,
all-pinned sum≠100 rejection, single active offer, manual over-limit
clamp/reject, and remove/bring-back recalculation).

## API routes (all under `/api/v1`)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Service + DB health. Returns HTTP 200 when the DB is up, HTTP 503 when it is down. |
| GET | `/keitaro/{resource}` | Cached reference dict (`offers`, `domains`, `groups`, `traffic_sources`); `?force_refresh=true` to bypass cache. |
| POST | `/campaigns` | Module 1: create campaign + 2 streams in Keitaro, persist locally. |
| GET | `/campaigns` | List persisted campaigns with nested streams + offers. |

### Module 2 — editor & two-way sync (all under `/api/v1`)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/campaigns/{campaign_id}/streams/{stream_id}/offers` | **Add Offer**: add a new offer or restore a `removed` one to `active`, recalc, mark dirty. Body: `{offer_id, offer_name?}`. |
| POST | `/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}/remove` | **Remove Offer**: soft-remove (`status=removed`, `current_share=0`, `is_pinned=false`), recalc among the rest, mark dirty. |
| POST | `/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}/bring-back` | **Bring Back**: `removed` → `active`, recalc, mark dirty. |
| PATCH | `/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}` | Set `current_share` (validated/clamped) and/or `is_pinned`, recalc, mark dirty. Body: `{current_share?, is_pinned?}`. An explicit `current_share` without `is_pinned` **auto-pins** the offer so the value sticks. |
| PATCH | `/streams/{stream_id}` | **Update redirect config** (Stream 1): set `redirect_url` and/or `geo_filters` (CSV country codes), mark dirty. Body: `{redirect_url?, geo_filters?}`. Push/Cancel then sync it. 404 if the stream is missing. |
| POST | `/streams/{stream_id}/cancel` | **Cancel**: roll back to `synced_*` (`current_share=synced_share`, `status=synced_status`); delete rows with `synced_status=null`; reset `is_pinned=false`; `is_dirty=false`. |
| POST | `/streams/{stream_id}/push` | **Push to KT**: `PUT /streams/{keitaro_id}` with the active offers' `current_share`; on success `synced_*=current/status`, `is_dirty=false`; on Keitaro error keeps dirty and returns HTTP 502. |
| POST | `/campaigns/{campaign_id}/fetch-streams` | **Fetch from KT**: `GET /campaigns/{keitaro_id}/streams`; upsert active offers (`synced=current=share_from_kt`), create new ones (name resolved from the cached offers dictionary, falling back to the ID), mark local-active offers missing upstream as `removed` (zeroed); `is_dirty=false`. |

**All seven editor responses return the full reloaded `Campaign`** (with nested
streams + offers, `selectinload`-ed after the mutation) so the frontend can
re-apply the whole campaign tree from one consistent payload. The offer rows
include `current_share`, `synced_share`, `is_pinned`, `status`, `synced_status`;
streams include `is_dirty`, `campaign_id`, `redirect_url` and `geo_filters`.

## Weight algorithm (`app/services/share_calculator.py`)

Pure, ORM-free functions (unit-tested in `tests/test_share_calculator.py`):

* The active offers of a stream always sum to **exactly 100** (when ≥1 active).
* **Pinned** offers (`is_pinned`) keep their weight fixed.
* `remaining = 100 - sum(pinned)` is split evenly (integer division) among the
  **unpinned** active offers; the rounding remainder is added to the **last**
  unpinned offer so the total is strictly 100.
* Edge cases:
  * **No active offers** → all shares forced to `0` (no division by zero).
  * **Single active offer** → it receives the full `100`.
  * **All active offers pinned, sum ≠ 100** → `ShareCalculationError` (HTTP 422).
  * **Pinned weights exceed 100** (with an unpinned offer still needing a share)
    → `ShareCalculationError` (HTTP 422).
  * **Manual share over the limit** (`100 - sum(other pinned)`) → **clamped** to
    the limit by default; pass `clamp=False` to reject instead.

> **Note on manual shares:** `recalc` redistributes the *unpinned* weight evenly,
> which would otherwise wipe a manually entered value. To make a manual share
> authoritative, the PATCH endpoint **auto-pins** the offer when you send
> `current_share` without an explicit `is_pinned` — the entered value then sticks
> and the remaining weight is split among the other unpinned offers. Send
> `{current_share: N, is_pinned: false}` explicitly if you want the value to be
> redistributed instead.

## Sync semantics (Module 2)

* The local DB is the **draft**; nothing is sent to Keitaro until **Push to KT**.
* `is_dirty=true` marks a stream with unsynced local edits (amber in the UI).
* **Cancel** discards the draft and restores the last synced snapshot; locally
  added offers that were never pushed (`synced_status=null`) are deleted. Pins
  are draft-only (there is no `synced_pinned` column), so **Cancel also resets
  `is_pinned=false`** on every rolled-back offer — this is intended behaviour.
* **Push** writes the active offers' shares upstream and refreshes `synced_*`.
* **Fetch** pulls the live streams/offer shares from Keitaro and reconciles the
  local draft to match (creating new offers—with names resolved from the cached
  offers dictionary—and marking disappeared ones removed).

## Module 1 payload shapes (Keitaro Admin API v1)

`POST /api/v1/campaigns` builds the following upstream payloads. Shapes marked
**verified** are taken from the official Keitaro Admin API OpenAPI document
(`https://admin-api.docs.keitaro.io/openapi.json`). Shapes marked
**assumption** could not be confirmed against the live stand in this
environment (the API key lives only in the off-limits `.env`, and no
credentials are present in `os.environ`), so they follow the documented schema
and are the first thing to re-check if a create call is rejected.

### Campaign create — `POST /campaigns`
```json
{
  "name": "<name>",
  "alias": "<slug>-<6hex>",
  "type": "position",
  "cost_type": "CPC",
  "cost_value": 0,
  "cost_auto": true,
  "domain_id": 1813,
  "group_id": "10332",
  "traffic_source_id": 836
}
```
- **verified**: `alias` + `name` are required; `type` ∈ {position, weight};
  `cost_type` ∈ {CPC, CPUC, CPM}; `domain_id` and `traffic_source_id` are
  integers.
- **assumption (group_id type)**: the OpenAPI types `group_id` as a **string**,
  so it is sent as `str(group_id)`. If the stand rejects this and requires an
  integer, change `"group_id": str(group_id)` to `"group_id": group_id` in
  `app/services/campaign_service.py`.

### Stream 1 (redirect) — `POST /streams`
```json
{
  "campaign_id": 123,
  "type": "regular",
  "name": "<name> - Stream 1",
  "position": 1,
  "schema": "redirect",
  "action_type": "http",
  "action_payload": "https://google.com",
  "filters": [{"name": "country", "mode": "accept", "payload": ["MX", "AU"]}]
}
```
- **verified**: `campaign_id`, `type`, `name`, `schema`, `action_type` are
  required; `type` ∈ {forced, regular, default}; `schema` ∈ {landings,
  redirect, action}; a filter is `{name, mode ∈ {accept, reject}, payload[]}`.
- **redirect target**: the URL is sent in `action_payload` (a plain URL string)
  — this is what the Keitaro admin reads to populate the redirect URL field. The
  target is persisted per-stream in `streams.redirect_url` (falls back to the
  `https://google.com` constant when unset).
- **country filter**: comes from the stream's own `streams.geo_filters`
  (comma-separated codes) when present, otherwise falls back to the campaign
  `geo`. Built as `[{"name": "country", "mode": "accept", "payload": [...]}]`.

### Stream 2 (landings) — `POST /streams`
```json
{
  "campaign_id": 123,
  "type": "regular",
  "name": "<name> - Stream 2",
  "position": 2,
  "schema": "landings",
  "action_type": "http",
  "offers": [{"offer_id": 42, "share": 100, "state": "active"}]
}
```
- **verified**: offer shape is `{offer_id, share, state ∈ {active, disabled}}`.
- **assumption**: `action_type` is sent as `"http"` purely because the schema
  marks it required; landings behaviour is driven by `schema` + `offers`. If the
  stand expects a different `action_type` for landings, adjust it here.

> Geo is required: an empty/whitespace-only `geo` is rejected with HTTP 422 and
> never produces a Stream 1 without a country filter.

## Notes

- `KEITARO_API_KEY` is only ever sent in the `Api-Key` header and is never
  written to logs, error messages or responses.
- The repo-root `.env` is excluded from the Docker build context; secrets are
  injected at runtime via `env_file` in `docker-compose.yml`.