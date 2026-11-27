# Keitaro Wrapper

Обёртка (wrapper) над рекламным трекером **Keitaro** для автоматизированного
создания кампаний и интерактивного управления весами офферов с двусторонней
синхронизацией. Локальная база данных служит «черновиком», а изменения
отправляются в Keitaro только по явному действию пользователя.

Репозиторий состоит из двух частей:

- **`backend/`** — FastAPI + async SQLAlchemy 2.0 + PostgreSQL 16 + Alembic.
- **`frontend/`** — React 18 + Vite + TypeScript + TailwindCSS.

---

## Содержание

1. [Архитектура проекта](#1-архитектура-проекта)
2. [Схема базы данных](#2-схема-базы-данных)
3. [Настройка `.env`](#3-настройка-env)
4. [Запуск через Docker Compose](#4-запуск-через-docker-compose)
5. [Локальный запуск без Docker](#5-локальный-запуск-без-docker)
6. [Команды миграций](#6-команды-миграций)
7. [Алгоритм расчёта весов](#7-алгоритм-расчёта-весов-share_calculator)
8. [Двусторонняя синхронизация](#8-двусторонняя-синхронизация)
9. [API-эндпоинты](#9-api-эндпоинты)
10. [Безопасность](#10-безопасность)

---

## 1. Архитектура проекта

```
┌────────────────┐      HTTP (JSON)      ┌──────────────────┐     Admin API v1     ┌───────────┐
│  frontend      │ ───────────────────▶  │     backend      │ ───────────────────▶ │  Keitaro  │
│  React/Vite/TS │ ◀───────────────────  │  FastAPI (async) │ ◀─────────────────── │  (трекер) │
│  TailwindCSS   │      /api/v1          └────────┬─────────┘                      └───────────┘
└────────────────┘                                 │ asyncpg
                                                   ▼
                                            ┌──────────────┐
                                            │ PostgreSQL 16│
                                            └──────────────┘
```

### Backend

- **FastAPI** — веб-фреймворк (асинхронные эндпоинты, Pydantic v2-схемы).
- **async SQLAlchemy 2.0** + **asyncpg** — асинхронный доступ к БД.
- **PostgreSQL 16** — хранилище локального «черновика» кампаний.
- **Alembic** — миграции схемы БД.
- **httpx** — асинхронный клиент Keitaro Admin API.
- **KeitaroClient** — тонкая обёртка над Admin API v1 (ключ только в заголовке
  `Api-Key`).
- **TTLCache** — in-memory кэш справочников Keitaro (TTL 60 с, coalescing
  параллельных промахов через `asyncio.Lock` на каждый ключ).

Структура `backend/`:

```
backend/
  app/
    main.py              # фабрика FastAPI + lifespan (клиент Keitaro, кэш) + глобальные обработчики ошибок
    core/config.py       # pydantic-settings (SecretStr для ключа, CORS)
    core/database.py     # async engine, async_sessionmaker, зависимость get_db
    models/              # Campaign, Stream, StreamOffer (Base в base.py)
    schemas/             # Pydantic v2 request/response модели
    api/v1/              # роутеры: health, keitaro, campaigns, streams
    services/            # KeitaroClient, TTLCache, campaign_service (Модуль 1),
                         #   share_calculator (чистая математика весов),
                         #   editor_service (Модуль 2)
  tests/                 # pytest: share_calculator, error_handling,
                         #   local_first (интеграционные, SQLite + fake Keitaro)
  alembic/               # async env.py + versions/
  alembic.ini
  pytest.ini
  Dockerfile
  requirements.txt
```

### Frontend

React 18 + Vite + TypeScript + TailwindCSS. Вся визуальная система — в стиле
`TelegramHubRouter` (тёмная палитра `#0A0A0A`/`#111111`, изумрудный акцент
`#10B981`, янтарная подсветка несохранённых изменений `#F59E0B`). Запросы к
`/api` проксируются через `vite.config.ts` на `http://backend:8000` (с
фоллбэком на `VITE_API_URL` / `http://localhost:8000` при запуске вне Docker).

---

## 2. Схема базы данных

Три таблицы (SQLAlchemy 2.0, `Base` — декларативный). Связь — «один ко многим»
с каскадным удалением (`ondelete="CASCADE"`).

### `campaigns` (модель `Campaign`)

Зеркало кампании Keitaro, отредактированное локально.

| Поле | Тип | Описание |
| --- | --- | --- |
| `id` | `int` PK | Локальный первичный ключ. |
| `keitaro_id` | `int \| None` unique, indexed | ID кампании в Keitaro. **`NULL`** для локального черновика, пока кампания не «заматериализована» на сервере первым `Push to KT`. |
| `name` | `str` | Имя кампании. |
| `alias` | `str \| None` | URL-безопасный алиас (slug + 6 hex). |
| `geo` | `JSONB` (`list[str]`) | Массив кодов стран, например `["MX", "AU", "RO"]`. |
| `domain_id` | `int \| None` | ID домена Keitaro. |
| `group_id` | `int \| None` | ID группы кампаний. |
| `traffic_source_id` | `int \| None` | ID источника трафика. |
| `is_deleted` | `bool` | Флаг **отложенного удаления** (PENDING DELETE). `false` по умолчанию. Для запушенной кампании `DELETE` лишь помечает её `is_deleted = true` (Keitaro не трогается); реальный `DELETE` в Keitaro + удаление локально происходят при следующем **Push All**. `Cancel` снимает флаг и восстанавливает кампанию из живого сервера. |
| `created_at` | `datetime` (tz) | Время создания (`server_default=now()`). |

### `streams` (модель `Stream`)

Поток (flow) кампании.

| Поле | Тип | Описание |
| --- | --- | --- |
| `id` | `int` PK | Локальный первичный ключ. |
| `campaign_id` | `int` FK → `campaigns.id` | Владелец-кампания (`CASCADE`). |
| `keitaro_id` | `int \| None` unique, indexed | ID потока в Keitaro. **`NULL`** для локального черновика, пока поток не создан на сервере первым `Push to KT`. |
| `name` | `str` | Имя потока. |
| `position` | `int` | Позиция (`1` или `2`). |
| `schema` | `str` | `"redirect"` или `"landings"`. |
| `redirect_url` | `str \| None` (`String(2048)`) | Редирект-таргет потока `redirect`. Шлётся в Keitaro как **`action_payload`** (плоская строка URL, не `action_options`). `NULL` → фоллбэк на константу `REDIRECT_URL = "https://google.com"`. У `landings` всегда `NULL`. |
| `geo_filters` | `str \| None` (`String(255)`) | CSV кодов стран для country accept-фильтра редирект-потока (например `"MX,AU,RO"`). `NULL` → фоллбэк на `campaign.geo`. У `landings` всегда `NULL`. |
| `is_dirty` | `bool` | Флаг несохранённых изменений (в UI — янтарный, активны `Push`/`Cancel`). |

### `stream_offers` (модель `StreamOffer`)

Оффер внутри потока с локальным и синхронизированным весом.

| Поле | Тип | Описание |
| --- | --- | --- |
| `id` | `int` PK | Локальный первичный ключ. |
| `stream_id` | `int` FK → `streams.id` | Поток-владелец (`CASCADE`). |
| `offer_id` | `int` | ID оффера в Keitaro. |
| `offer_name` | `str` | Отображаемое имя оффера. |
| `current_share` | `int` | Текущий вес в черновике (`0..100`). |
| `synced_share` | `int` | Последний вес, подтверждённый в Keitaro (`0`, если ещё не пушился). |
| `is_pinned` | `bool` | Закреплён ли вес (Pin). |
| `status` | `Enum("active","removed")` | Текущий статус в черновике. |
| `synced_status` | `Enum \| None` | Подтверждённый статус; `None` = добавлен локально и ни разу не пушился. |

---

## 3. Настройка `.env`

В корне проекта должен лежать файл `.env` (он в `.gitignore` и **никогда** не
коммитится). За основу берётся `.env.example`:

```sh
cp .env.example .env
```

Переменные окружения:

| Переменная | Назначение |
| --- | --- |
| `KEITARO_API_URL` | Базовый URL Admin API Keitaro **включая** суффикс `/admin_api/v1`. |
| `KEITARO_API_KEY` | Ключ Admin API. Хранится как `SecretStr`, передаётся только в заголовке `Api-Key`. |
| `DATABASE_URL` | DSN БД: `postgresql+asyncpg://postgres:postgres@db:5432/keitaro_wrapper`. |
| `BACKEND_CORS_ORIGINS` | Разрешённые браузерные origin'ы через запятую. |
| `VITE_API_URL` | (Опционально) явный базовый URL API для локального запуска фронтенда вне Docker. |

> ⚠️ **ВНИМАНИЕ:** не коммитьте `.env` и не публикуйте реальный
> `KEITARO_API_KEY` ни в логах, ни в тикетах, ни в скриншотах. Файл `.env`
> исключён из git и из build-контекста Docker; секреты подставляются в
> рантайме через `env_file` в `docker-compose.yml`.

---

## 4. Запуск через Docker Compose

Из корня репозитория:

```sh
docker compose up --build
```

Что происходит:

1. Сервис **`db`** (PostgreSQL 16) поднимается с healthcheck
   (`pg_isready -U postgres -d keitaro_wrapper`).
2. Сервис **`backend`** дожидается healthy-статуса `db`, затем выполняет
   `alembic upgrade head` и запускает `uvicorn` на порту **8000**.
3. Сервис **`frontend`** стартует после healthy-бэкенда и публикуется на
   порту **5173** (внутри контейнера — nginx на 80).

Порты: `8000` (backend), `5173` (frontend), `5432` (postgres). Проверка
готовности бэкенда: `GET http://localhost:8000/api/v1/health`.

Остановка и удаление томов:

```sh
docker compose down          # остановить
docker compose down -v       # остановить + удалить том БД (pgdata)
```

---

## 5. Локальный запуск без Docker

### Backend

```sh
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Для локального (не-docker) запуска укажите в `.env` `DATABASE_URL` на
`localhost`, например
`postgresql+asyncpg://postgres:postgres@localhost:5432/keitaro_wrapper`.

### Frontend

```sh
cd frontend
npm install
npm run dev
```

Vite поднимается на `http://localhost:5173` и проксирует `/api` на бэкенд.
При запуске вне Docker можно задать `VITE_API_URL=http://localhost:8000` — **как переменную
окружения оболочки или в `frontend/.env`** (Vite читает `.env` только из своего каталога
`frontend/`; значение в корневом `.env` dev-сервер игнорирует). Без неё работает дефолтный
относительный прокси `/api` → `http://localhost:8000`.

---

## 6. Команды миграций

Выполняются из каталога `backend/` (в venv или внутри контейнера):

```sh
alembic upgrade head                       # применить все миграции
alembic downgrade -1                        # откатить одну ревизию назад
alembic downgrade base                      # откатить всё
alembic revision --autogenerate -m "msg"    # сгенерировать новую ревизию по моделям
alembic current                             # текущая ревизия
alembic history                             # история ревизий
```

`alembic/env.py` берёт `DATABASE_URL` из настроек приложения (а не из
`alembic.ini`), поэтому секреты не дублируются в конфиге.

### Ревизии

| Ревизия | Что делает |
| --- | --- |
| `0001_initial` | Базовая схема: `campaigns`, `streams`, `stream_offers` (с native-enum `offer_status`). |
| `0002_nullable_keitaro_id` | Делает `campaigns.keitaro_id` и `streams.keitaro_id` **nullable** (`ALTER COLUMN ... DROP NOT NULL`) для локальных черновиков. Уникальные индексы сохраняются — Postgres допускает несколько `NULL`. |
| `0003_campaign_is_deleted` | Добавляет `campaigns.is_deleted` (`boolean NOT NULL server_default false`) — флаг отложенного удаления (PENDING DELETE). |
| `0004_stream_redirect_config` | Добавляет `streams.redirect_url` (`varchar(2048) null`) и `streams.geo_filters` (`varchar(255) null`) — конфиг редирект-потока (URL + country-фильтр). |

---

## 7. Алгоритм расчёта весов (`share_calculator`)

Чистый, ORM-независимый модуль `app/services/share_calculator.py` (полностью
покрыт юнит-тестами). Инварианты:

- Сумма `current_share` всех **active**-офферов потока всегда равна **ровно
  100** (если есть хотя бы один active-оффер).
- **Закреплённые** офферы (`is_pinned == True`) сохраняют свой вес неизменным.
- Остаток `remaining = 100 - sum(pinned)` делится **равномерно** (целочисленное
  деление) между незакреплёнными (`is_pinned == False`) active-офферами.
- **Остаток от округления** добавляется к **последнему** незакреплённому
  офферу, чтобы сумма строго равнялась 100.

Пример: закреплён `50`, три незакреплённых → `remaining = 50`, по `16` каждому
и остаток `2` на последний → `[50, 16, 16, 18]`.

### Краевые случаи

| Ситуация | Поведение |
| --- | --- |
| Нет active-офферов | Все веса принудительно `0` (нет деления на ноль). |
| Один active-оффер (не закреплён) | Получает весь `100`. |
| Все active закреплены, сумма ≠ 100 | `ShareCalculationError` → **HTTP 422** (ясное сообщение: открепите оффер или поправьте веса). |
| Сумма закреплённых > 100 | `ShareCalculationError` → **HTTP 422**. |
| Ручной ввод веса сверх лимита `100 - sum(other pinned)` | По умолчанию **зажимается** (`clamp=True`) до лимита; при `clamp=False` — `ShareCalculationError` → **HTTP 422**. |
| Отрицательный ручной вес | Зажимается до `0`. |

> **Про ручной ввод:** `recalc` перераспределяет вес *незакреплённых* офферов
> равномерно, что иначе стёрло бы введённое вручную значение. Поэтому PATCH
> **автоматически закрепляет** оффер, если передан `current_share` без явного
> `is_pinned` — тогда введённое значение сохраняется, а остаток делится между
> остальными незакреплёнными. Чтобы значение, наоборот, перераспределилось,
> отправьте `{current_share: N, is_pinned: false}` явно.

---

## 8. Двусторонняя синхронизация

Локальная БД — это **черновик (draft)**. `POST /campaigns` создаёт **только**
локальный черновик и **не** обращается к Keitaro на запись. Ничего не уходит в
Keitaro, пока пользователь не нажмёт **Push to KT**. Флаг `stream.is_dirty = True`
подсвечивает поток с несохранёнными изменениями (янтарный в UI).

| Действие | Эндпоинт | Что делает |
| --- | --- | --- |
| **Add Offer** | `POST .../offers` | Добавляет новый оффер или восстанавливает `removed` → `active`, пересчитывает веса, `is_dirty = True`. |
| **Remove Offer** | `POST .../offers/{offer_id}/remove` | Мягкое удаление: `status = removed`, `current_share = 0`, `is_pinned = False`, перераспределяет вес, `is_dirty = True`. |
| **Bring Back** | `POST .../offers/{offer_id}/bring-back` | Возвращает `removed` → `active`, пересчитывает веса, `is_dirty = True`. |
| **Pin / Share** | `PATCH .../offers/{offer_id}` | Задаёт `current_share` (валидируется/зажимается) и/или `is_pinned`, пересчитывает, `is_dirty = True`. |
| **Update Stream Config** | `PATCH /streams/{stream_id}` | Локальная правка редирект-конфига потока: `redirect_url` и/или `geo_filters` (CSV стран). Проставляет `is_dirty = True`, Keitaro **не** вызывается. Тело `{redirect_url?, geo_filters?}` (хотя бы одно). `404`, если потока нет. Push/Cancel затем синхронизируют через существующие пути. У `landings`-потоков поля остаются `NULL`. |
| **Push to KT (поток)** | `POST /streams/{stream_id}/push` | **Запись в Keitaro только этого потока.** Если кампания ещё не на сервере (`keitaro_id = NULL`) — сначала `POST /campaigns`, затем `POST /streams` **только для целевого потока** (соседние остаются локальными черновиками: `keitaro_id = NULL`, `is_dirty = True`). Если кампания уже на сервере — строго `PUT /streams/{keitaro_id}` целевого потока (соседи не трогаются). На успехе у целевого потока `synced_* = current/status`, `is_dirty = False`. При любой ошибке Keitaro — откат (без частичного коммита `keitaro_id`), `is_dirty` остаётся `True`, **HTTP 502**. |
| **Push All (кампания)** | `POST /campaigns/{campaign_id}/push` | Пуш **всей** кампании. Если `is_deleted = true` — **удаляет** кампанию: `DELETE /campaigns/{keitaro_id}` в Keitaro (404 игнорируется) + удаление локально, ответ `{"detail": "Campaign #N deleted from Keitaro", "deleted": true}`. Если черновик (`keitaro_id = NULL`) — создаёт кампанию + **все** потоки. Если уже в Keitaro — пушит только `is_dirty`-потоки (чистые не трогает). Одна транзакция; ошибка Keitaro → откат + **502**. |
| **Delete (кампания, отложенное)** | `DELETE /campaigns/{campaign_id}` | **Локальный deferred-delete.** Черновик (`keitaro_id = NULL`) удаляется сразу (`{"detail": "Draft campaign deleted", "deleted": true}`). Запушенная кампания помечается `is_deleted = true` + `is_dirty = true` **без обращения к Keitaro** и возвращается как `CampaignOut`; реальное удаление — при следующем **Push All**, а **Cancel** восстанавливает её из живого сервера. |
| **Cancel (поток)** | `POST /streams/{stream_id}/cancel` | Если поток ни разу не пушился (`keitaro_id = NULL`) — локальный черновик потока (и его офферы) **удаляется**. Иначе — **чтение живого** состояния с сервера (`GET /streams/{id}`) и перезапись локального черновика из него (см. ниже). |
| **Cancel (кампания)** | `POST /campaigns/{campaign_id}/cancel` | Если кампания ни разу не пушилась — **удаляется** целиком, ответ `{"detail": "Draft campaign discarded", "deleted": true}`. Если помечена `is_deleted` (PENDING DELETE) — **восстанавливает** её: снимает флаг и перечитывает живое состояние. Иначе — `GET /campaigns/{keitaro_id}/streams` и перезапись всех локальных потоков/офферов из живого сервера. |
| **Fetch from KT (кампания)** | `POST /campaigns/{campaign_id}/fetch-streams` | `GET /campaigns/{keitaro_id}/streams` и разбор различий (см. ниже). |
| **Fetch All from KT** | `POST /campaigns/fetch-all` | `GET /campaigns`, затем для каждой — `GET /campaigns/{id}/streams`. Отсутствующие локально кампании **создаются** (потоки + офферы, `current = synced = share`); чистые локальные — **обновляются** (как `fetch-streams`); с несохранёнными правками (`is_dirty`) или `is_deleted` — **пропускаются** (не перезаписываются). 404 по одной кампании пропускается без ошибки. Возвращает сводку `{campaigns_fetched, streams_fetched, campaigns_skipped}`. Ошибка Keitaro → **502**. |

### Логика Cancel / Fetch (diff с живым сервером)

- Офферы, присутствующие в Keitaro, upsert'ятся как `active` с
  `synced_share = current_share = share_from_kt` и `is_pinned = False`.
- Новые офферы Keitaro, ещё не отслеживаемые локально, создаются как `active`
  (имя берётся из кэшированного справочника офферов, иначе — числовой ID).
- Локальные `active`-офферы, **пропавшие** из ответа Keitaro (удалены вручную в
  админке), переводятся в `status = removed`, `synced_status = removed`,
  веса обнуляются.
- Локальные офферы, добавленные и ни разу не пушившиеся (`synced_status = None`),
  удаляются.
- Каждый затронутый поток помечается `is_dirty = False`.

> **Redirect-поток (`schema = "redirect"`):** целевой URL передаётся в Keitaro
> полем **`action_payload`** (плоская строка, по умолчанию `https://google.com`),
> а country accept-фильтр — из `stream.geo_filters` (CSV) с фоллбэком на
   > `campaign.geo`. При Fetch/cancel/fetch-all `action_payload` и country-фильтр
> парсятся обратно в `stream.redirect_url` / `stream.geo_filters`. Это именно то,
> что отображается в поле «URL» на вкладке «Схема» в админке Keitaro.

> **Примечание о Cancel и Pin:** в БД нет колонки `synced_pinned`, поэтому
> Cancel также сбрасывает `is_pinned = False` на всех откатываемых офферах —
> закрепления являются чисто черновиковым понятием и не переживают Cancel. Это
> намеренное поведение.

Все мутирующие операции Модуля 2 возвращают **полностью перезагруженную
`Campaign`** (со вложенными `streams` + `offers`, `selectinload` после
мутации), чтобы фронтенд мог переприменить всё дерево кампании из одного
согласованного ответа.

---

## 9. API-эндпоинты

Все пути — с префиксом `/api/v1`.

| Метод | Путь | Описание |
| --- | --- | --- |
| `GET` | `/health` | Здоровье сервиса и БД. `200`, когда БД доступна; `503` (`degraded`), когда недоступна. |
| `GET` | `/keitaro/{resource}` | Прокси кэшированного справочника (`offers`, `domains`, `groups`, `traffic_sources`); `?force_refresh=true` обходит кэш. Неизвестный ресурс → `404`. Ошибка Keitaro → `502`. |
| `POST` | `/campaigns` | **Модуль 1 (local-first)**: создать **локальный черновик** кампании + 2 потоков (`keitaro_id = NULL`, `is_dirty = True`). Keitaro **не** вызывается на запись (только чтение справочников, best-effort). `201`. Пустой `geo` → `422`. |
| `GET` | `/campaigns` | Список локально сохранённых кампаний с вложенными потоками и офферами. |
| `POST` | `/campaigns/{campaign_id}/streams/{stream_id}/offers` | **Add Offer**. Тело: `{offer_id, offer_name?}`. |
| `POST` | `/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}/remove` | **Remove Offer** (мягкое удаление). |
| `POST` | `/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}/bring-back` | **Bring Back** (`removed` → `active`). Конфликт (уже active) → `409`. |
| `PATCH` | `/campaigns/{campaign_id}/streams/{stream_id}/offers/{offer_id}` | Задать `current_share` и/или `is_pinned`. Тело: `{current_share?, is_pinned?}`. Невозможная математика → `422`. |
| `PATCH` | `/streams/{stream_id}` | **Update Stream Config**: правка `redirect_url` / `geo_filters` редирект-потока (локально, `is_dirty = True`). Тело: `{redirect_url?, geo_filters?}`. `404`, если потока нет. |
| `POST` | `/streams/{stream_id}/cancel` | **Cancel (поток)**: удалить непушившийся черновик или перезаписать из живого Keitaro. Ошибка Keitaro → `502`. |
| `POST` | `/streams/{stream_id}/push` | **Push to KT (поток)**: запись **только этого потока**. Черновик → `POST /campaigns` + `POST /streams` только целевого потока (соседи остаются черновиками); иначе `PUT /streams/{keitaro_id}` целевого. Ошибка Keitaro → `502` (черновик остаётся dirty). |
| `POST` | `/campaigns/{campaign_id}/push` | **Push All (кампания)**: `is_deleted` → `DELETE` в Keitaro (404 игнор) + удаление локально (`{"deleted": true}`); черновик → создать кампанию + все потоки; иначе пушить только `is_dirty`-потоки. Ошибка Keitaro → `502`. |
| `DELETE` | `/campaigns/{campaign_id}` | **Delete (отложенное)**: черновик → удалить сразу (`{"deleted": true}`); запушенная → `is_deleted = true` + `is_dirty = true` без вызова Keitaro, вернуть `CampaignOut`. |
| `POST` | `/campaigns/{campaign_id}/cancel` | **Cancel (кампания)**: удалить непушившийся черновик (`{"deleted": true}`), восстановить pending-delete из живого Keitaro, либо перезаписать всё из живого Keitaro. Ошибка Keitaro → `502`. |
| `POST` | `/campaigns/{campaign_id}/fetch-streams` | **Fetch from KT**: синхронизация с живыми потоками Keitaro. Ошибка Keitaro → `502`. |
| `POST` | `/campaigns/fetch-all` | **Fetch All from KT**: импорт/обновление всех кампаний; сводка `{campaigns_fetched, streams_fetched, campaigns_skipped}`. Dirty/pending-delete пропускаются; 404 по кампании игнорируется. Ошибка Keitaro → `502`. |

### Коды ошибок

| Код | Когда |
| --- | --- |
| `400` | PATCH без полей (`{}`) либо оффер не принадлежит потоку. |
| `404` | Кампания/поток не найдены, либо поток не принадлежит указанной кампании, либо неизвестный справочник. |
| `409` | Операция конфликтует с текущим состоянием (например, Bring Back для уже active-оффера). |
| `422` | Математика весов невозможна (все закреплены с суммой ≠ 100, превышение лимита) или пустой/невалидный `geo`. |
| `502` | Любой сбой обращения к Keitaro (сеть, не-2xx ответ). Сообщение безопасно — без ключа и заголовков. |
| `500` | Непредвиденная ошибка. Возвращается **generic** JSON `{"detail": "Internal server error."}` без стектрейса и внутренних деталей (полный трейсбек пишется только в лог сервера). |

---

## 10. Безопасность

- **Ключ Keitaro только в заголовке `Api-Key`.** `KeitaroClient` подставляет
  `KEITARO_API_KEY` исключительно в заголовок запроса; он никогда не логируется,
  не сохраняется в БД и не возвращается в ответах.
- **`SecretStr`.** В `core/config.py` ключ хранится как `pydantic.SecretStr`, что
  исключает его случайное попадание в `repr`, логи и трейсбеки. Значение
  извлекается через `get_secret_value()` только в момент формирования заголовка.
- **Редакция в ошибках.** Функция `redact()` в `keitaro_client.py` вырезает
  ключ из текста любой ошибки (включая тело ответа Keitaro и текст сетевых
  исключений) — даже если апстрим «эхом» вернёт заголовок, ключ не утечёт.
  Гарантия закреплена тестами в `tests/test_error_handling.py`.
- **Generic 500.** Глобальный catch-all обработчик в `main.py` возвращает
  обезличенный `500` без стектрейса; детали — только в логе сервера.
- **`.env` в `.gitignore`.** Реальный `.env` (и `.env.*`, кроме `.env.example`)
  исключён из git и из build-контекста Docker; секреты подаются в рантайме через
  `env_file`.
- **CORS.** Разрешены только локальные origin'ы (`localhost:5173`,
  `localhost:3000`) и внутренние docker-адреса.

---

## Тесты

Из каталога `backend/` (с установленными зависимостями):

```sh
pytest -q
```

Сюита покрывает чистую математику весов (`share_calculator`), редакцию секретов
в ошибках (`error_handling`) и **local-first** интеграцию (`local_first` +
`push_all_delete_fetch` + `redirect_config`, через `TestClient` + temp-SQLite +
fake Keitaro без сети): создание черновика без записи в Keitaro, **поточечный
Push** (создаёт кампанию + только целевой поток; сосед остаётся черновиком; на
существующей — `PUT` только целевого), **Push All** (создание всего черновика /
пуш только dirty-потоков / очистка pending-delete с игнором 404), **отложенное
удаление** (черновик исчезает сразу; запушенная → `is_deleted` без вызова Keitaro;
Cancel восстанавливает), **Fetch All** (создание/обновление/пропуск dirty/deleted,
сводка счётчиков, игнор 404), **redirect-конфиг** (`action_payload` = URL +
country-фильтр из `geo_filters` при создании/обновлении потока, парсинг обратно
при Fetch, `PATCH /streams/{id}`), удаление непушившихся черновиков при Cancel,
перезапись из живого сервера, и регрессию MissingGreenlet (сериализация
`CampaignOut` со вложенными `offers` без 500).