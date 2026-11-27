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
    api/v1/              # routers: health, keitaro, campaigns
    services/            # KeitaroClient, TTLCache, campaign_service (Module 1)
  alembic/               # async env.py + versions/0001_initial.py
  alembic.ini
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

## API routes (all under `/api/v1`)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Service + DB health. Returns HTTP 200 when the DB is up, HTTP 503 when it is down. |
| GET | `/keitaro/{resource}` | Cached reference dict (`offers`, `domains`, `groups`, `traffic_sources`); `?force_refresh=true` to bypass cache. |
| POST | `/campaigns` | Module 1: create campaign + 2 streams in Keitaro, persist locally. |
| GET | `/campaigns` | List persisted campaigns with nested streams + offers. |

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
  "action_options": {"url": "https://google.com"},
  "filters": [{"name": "country", "mode": "accept", "payload": ["MX", "AU"]}]
}
```
- **verified**: `campaign_id`, `type`, `name`, `schema`, `action_type` are
  required; `type` ∈ {forced, regular, default}; `schema` ∈ {landings,
  redirect, action}; a filter is `{name, mode ∈ {accept, reject}, payload[]}`.
- **assumption**: the redirect URL is carried in `action_options.url`
  (the request schema exposes `action_options`, not `action_payload`). If the
  stand reads the URL from `action_payload` instead, move it there.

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