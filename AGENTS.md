# AGENTS.md — Контекст проекта Keitaro Wrapper (Adrobot ТЗ)

Этот файл является единым источником истины для всех AI-агентов (Orchestrator, Backend Coder, Frontend Coder, Adversarial Reviewer), работающих над репозиторием.

## 1. Обзор проекта и окружение
* **Цель:** Обёртка (Wrapper) над рекламным трекером Keitaro для автоматизированного создания кампаний и интерактивного управления весами офферов с двусторонней синхронизацией.
* **Стек:**
  * **Backend:** Python 3.12+, FastAPI, async SQLAlchemy 2.0, PostgreSQL 16 (`asyncpg`), Alembic, `httpx`, Pydantic v2.
  * **Frontend:** React 18+, Vite, TypeScript, TailwindCSS.
  * **Инфраструктура:** Docker & `docker-compose.yml`.
* **Доступ к стенду (`KT Emulator`):**
  * В корне проекта уже есть `.env` с переменными `KEITARO_API_URL`, `KEITARO_API_KEY` и `DATABASE_URL` (`postgresql+asyncpg://postgres:postgres@db:5432/keitaro_wrapper`).
  * Перед реализацией `KeitaroClient` обязательно прочитай `.env` и выполни пробные GET-запросы к стенду (`/offers`, `/domains`, `/groups`, `/traffic_sources`, `/campaigns`), чтобы сверить точную схему полей.
  * **Безопасность:** Никогда не выводи `KEITARO_API_KEY` в логи, терминал, UI или коммиты.

---

## 2. Бизнес-логика и архитектура Backend

### Схема базы данных (SQLAlchemy 2.0 + Alembic)
1. **`Campaign`:**
   * `id: int` (локальный PK)
   * `keitaro_id: int | None` (уникальный ID кампании в Keitaro, indexed, **nullable** — `NULL` у локального черновика до первого `Push to KT`)
   * `name: str`
   * `alias: str | None`
   * `geo: list[str]` (JSONB / JSON массив кодов стран, например `["MX", "AU", "RO"]`)
   * `domain_id: int | None`, `group_id: int | None`, `traffic_source_id: int | None`
   * `is_deleted: bool` (флаг **отложенного удаления** / PENDING DELETE; `default=False`, `server_default=text("false")`, `nullable=False`. Запушенная кампания при `DELETE` лишь помечается `is_deleted=True` без вызова Keitaro; реальный `DELETE /campaigns/{keitaro_id}` + удаление локально — при следующем `Push All`; `Cancel` снимает флаг и восстанавливает из живого сервера.)
   * `created_at: datetime`
2. **`Stream`:**
   * `id: int` (локальный PK)
   * `campaign_id: int` (FK $\rightarrow$ `Campaign.id`, `ondelete="CASCADE"`)
   * `keitaro_id: int | None` (уникальный ID потока в Keitaro, indexed, **nullable** — `NULL` у локального черновика до первого `Push to KT`)
   * `name: str`
   * `position: int` (`1` или `2`)
   * `schema: str` (`"redirect"` или `"landings"`)
   * `redirect_url: str | None` (`String(2048)`, nullable) — редирект-таргет потока `redirect`; шлётся в Keitaro как `action_payload` (плоская строка URL). `None` → фоллбэк на константу `REDIRECT_URL = "https://google.com"`. У `landings` всегда `None`.
   * `geo_filters: str | None` (`String(255)`, nullable) — CSV кодов стран для country accept-фильтра редирект-потока (например `"MX,AU,RO"`). `None` → фоллбэк на `campaign.geo`. У `landings` всегда `None`.
   * `is_dirty: bool` (флаг несохранённых изменений конкретного потока; при `True` в UI подсвечивается янтарным цветом и активируются кнопки `Push to KT` и `Cancel`)
3. **`StreamOffer`:**
   * `id: int` (локальный PK)
   * `stream_id: int` (FK $\rightarrow$ `Stream.id`, `ondelete="CASCADE"`)
   * `offer_id: int` (ID оффера в Keitaro)
   * `offer_name: str`
   * `current_share: int` (текущий вес в UI, `0..100`)
   * `synced_share: int` (последний вес, подтверждённый в Keitaro; `0` если оффер добавлен локально и ещё не пушился)
   * `is_pinned: bool` (закреплён ли вес кнопкой Pin)
   * `status: Enum("active", "removed")`
   * `synced_status: Enum("active", "removed") | None`

### Кэширование справочников и сетевая связность (CORS / Proxy)
* **Справочники Keitaro (`GET /api/v1/keitaro/offers`, `/domains`, `/groups`, `/traffic_sources`):**
  * Бэкенд проксирует справочники из Keitaro API и кэширует их в памяти с TTL 60 секунд (плюс поддерживает query-параметр `?force_refresh=true`), чтобы автокомплит офферов в UI работал мгновенно без спама внешними запросами.
* **CORS и Docker-сеть:**
  * В FastAPI настроить `CORSMiddleware` (разрешить `http://localhost:5173`, `http://localhost:3000` и внутренние адреса Docker).
  * На фронтенде настроить проксирование запросов `/api` через `vite.config.ts` (и/или `nginx` в production-сборке) на `http://backend:8000` (с фоллбэком на `VITE_API_URL` / `http://localhost:8000` при локальном запуске вне Docker).

### Модуль 1: «Создаватор» кампаний (`POST /api/v1/campaigns`) — LOCAL-FIRST
* **Архитектура:** строго **local-first (draft-first)**. Эндпоинт создаёт **только локальный черновик** в Postgres и **не выполняет никаких записей в Keitaro**. Единственный путь записи в Keitaro — кнопка `Push to KT` (Модуль 2).
* **Входные данные:** `name: str`, `geo: str` (строка кодов стран через запятую, например `"MX,AU,RO"` $\rightarrow$ парсится в `["MX", "AU", "RO"]`; пустой geo $\rightarrow$ `422`), `offer_id: int`, опционально `domain_id`, `group_id`, `traffic_source_id`.
* **Дефолты (только чтение справочников, best-effort):** Если `domain_id`, `group_id` или `traffic_source_id` не переданы, найти через Keitaro API домен `in.posdk.xyz` (на стенде отсутствует → первый доступный домен), группу `FORTESTS` и источник `FORTESTS`. `offer_name` берётся из справочника офферов (best-effort). Если Keitaro недоступен — id остаются `None` (разрешаются позже при Push), черновик всё равно создаётся.
* **Что сохраняется локально (одна транзакция):**
  1. `Campaign(keitaro_id=None, ...)` с сохранёнными `domain_id`/`group_id`/`traffic_source_id` и `geo`.
  2. **Поток 1** (`keitaro_id=None`, `position=1`, `schema="redirect"`, `redirect_url=data.redirect_url or "https://google.com"`, `geo_filters=<geo CSV>`, `is_dirty=True`). Редирект-таргет и geo сохраняются на потоке и при Push уходят в Keitaro как `action_payload` + country accept-фильтр.
  3. **Поток 2** (`keitaro_id=None`, `position=2`, `schema="landings"`, `is_dirty=True`).
  4. Оффер на потоке 2 (`current_share=100`, `synced_share=0`, `status="active"`, `synced_status=None`, `is_pinned=False`).
  5. Кампания перезагружается через `selectinload(Campaign.streams).selectinload(Stream.offers)` и возвращается как `CampaignOut` (регрессия MissingGreenlet исключена).

### Модуль 2: «Редактор» и двусторонняя синхронизация
Редактор работает с локальным состоянием в БД (черновик) и синхронизирует его с Keitaro по кнопкам. **Add/Remove/Bring Back/Share/Pin работают только с локальной БД** (ставят `is_dirty=True`, Keitaro не вызывают).

* **Математика весов (`share_calculator.py`):**
  * Сумма `current_share` всех `active` офферов в потоке всегда равна `100` (если есть хотя бы 1 активный оффер).
  * Закреплённые офферы (`is_pinned == True`) сохраняют свой вес неизменным.
  * Оставшийся процент (`100 - sum(pinned)`) перераспределяется между незакреплёнными (`is_pinned == False`) активными офферами; остаток от округления компенсируется на последнем незакреплённом оффере, чтобы сумма строго равнялась `100`.
  * Обработать краевые случаи: деление на 0, попытка закрепить все офферы с суммой $\neq 100$, ручной ввод веса больше доступного лимита (`100 - sum(other_pinned)`).
* **Операции редактора:**
  1. **Add Offer:** добавляет оффер (или восстанавливает из `removed` в `active`), пересчитывает веса, ставит `stream.is_dirty = True`.
  2. **Remove Offer:** мягкое удаление — переводит в `status = "removed"`, `current_share = 0`, `is_pinned = False`, перераспределяет вес среди оставшихся `active`, ставит `stream.is_dirty = True`.
  3. **Bring Back:** возвращает оффер из `removed` в `active`, пересчитывает веса, ставит `stream.is_dirty = True`.
  3b. **Update Stream Config (PATCH `/streams/{stream_id}`, НОВЫЙ):** локальная правка редирект-конфига потока — `redirect_url` и/или `geo_filters` (CSV стран); проставляет `stream.is_dirty = True`; Keitaro НЕ вызывается. Тело `StreamConfigPatch {redirect_url?, geo_filters?}` (хотя бы одно). `404` если потока нет. Push/Cancel затем синхронизируют через существующие пути. У `landings`-потоков поля остаются `None`.
  4. **Cancel (поток, `POST /streams/{stream_id}/cancel`):**
     * Если `stream.keitaro_id is None` (непушившийся черновик): поток и его офферы **удаляются** из локальной БД (cascade).
     * Иначе: **чтение живого** состояния с сервера (`client.get_stream(keitaro_id)` → `GET /streams/{id}`) и перезапись локального черновика: KT-офферы upsert как `active` (`current_share=synced_share=share_from_kt`, `is_pinned=False`); локальные `active`-офферы, пропавшие из KT → `removed`/`synced_status=removed`/веса 0; локальные офферы с `synced_status is None` (не пушились) удаляются; `is_dirty=False`.
  5. **Cancel (кампания, `POST /campaigns/{campaign_id}/cancel`, НОВЫЙ):**
     * Если `campaign.keitaro_id is None`: кампания целиком удаляется (cascade), ответ `{"detail":"Draft campaign discarded","deleted":true}`.
     * Иначе: `GET /campaigns/{keitaro_id}/streams` и перезапись всех локальных потоков/офферов из живого сервера (те же правила, `is_pinned=False`, `is_dirty=False`).
     * Ошибка Keitaro при cancel-запушенного → `502`, локальных изменений нет.
  6. **Push to KT (поток, `POST /streams/{stream_id}/push`, запись ОДНОГО потока):**
     * Загрузить поток + кампанию (`selectinload`). Собрать payload из **локального** черновика.
     * Если `campaign.keitaro_id is None` (DRAFT): `POST /campaigns` (сохранённые name/alias/type/cost/domain/group/traffic_source), проставить `campaign.keitaro_id`. Затем `POST /streams` **ТОЛЬКО для целевого потока** (stream1 → redirect, `action_payload = stream.redirect_url or REDIRECT_URL` + country accept-фильтр из `stream.geo_filters` (CSV) с фоллбэком на `campaign.geo`; stream2 → landings + его active-офферы), проставить `target.keitaro_id`. **Соседний поток остаётся локальным черновиком** (`keitaro_id=None`, `is_dirty=True`).
     * Если `campaign.keitaro_id != None`: строго `PUT /streams/{target.keitaro_id}` целевого потока. Соседние потоки НЕ трогаются. Старый цикл «создать все недостающие соседние потоки» из поточечного пути удалён.
     * На успехе: у целевого потока `synced_share=current_share`, `synced_status=status`, `is_dirty=False`. Коммит; reload; `CampaignOut`.
     * При **любой** ошибке Keitaro: rollback (без частичного коммита `keitaro_id`), `is_dirty` остаётся `True`, поднимается `KeitaroAPIError` → `502` (redacted).
  7. **Push All (кампания, `POST /campaigns/{campaign_id}/push` → `CampaignOut` или `{deleted:true}`):**
     * Если `campaign.is_deleted is True`: `DELETE /campaigns/{keitaro_id}` в Keitaro (404 игнорируется через `KeitaroNotFound`), затем `DELETE` кампании из локальной БД; ответ `{"detail":"Campaign #N deleted from Keitaro","deleted":true}`.
     * Иначе если `campaign.keitaro_id is None` (DRAFT): `POST /campaigns` + `POST /streams` для **ВСЕХ** потоков; проставить `keitaro_id`; у всех `is_dirty=False` + `synced_*=current`.
     * Иначе (уже в KT): для **каждого** потока с `is_dirty=True` — `PUT /streams/{keitaro_id}` (или `POST`, если сосед ещё черновик); `is_dirty=False` + `synced_*=current`. Чистые не трогаются.
     * Одна транзакция; ошибка Keitaro → rollback + `502`. Reload; `CampaignOut`.
  8. **Delete (кампания, отложенное, `DELETE /campaigns/{campaign_id}`):**
     * Если `campaign.keitaro_id is None` (DRAFT): кампания удаляется из локальной БД немедленно, ответ `{"detail":"Draft campaign deleted","deleted":true}`.
     * Иначе: `campaign.is_deleted=True` + потоки помечаются `is_dirty=True` (колонки `campaign.is_dirty` нет — dirty выводится из потоков). Keitaro НЕ вызывается. Коммит; reload; `CampaignOut` (с `is_deleted=true`).
     * `Cancel` кампании с `is_deleted=True` **восстанавливает** её: в начале `cancel_campaign` флаг снимается (`is_deleted=False`) и выполняется путь живого чтения.
  9. **Fetch Streams from KT:** остаётся как есть (живое чтение `GET /campaigns/{keitaro_campaign_id}/streams`):
     * Существующие в KT офферы обновляет/создаёт как `active` (`synced_share = current_share = share_from_kt`).
     * Офферы, которые в локальной БД были `active`, но пропали из ответа KT, переводит в `status = "removed"`, `synced_status = "removed"`, `current_share = 0`, `synced_share = 0`.
     * Сбрасывает `stream.is_dirty = False`.
      * Для `redirect`-потока дополнительно парсит `action_payload` (строка URL; dict-вариант → ключи `url`/`value` или `str()`) в `stream.redirect_url` и country accept-фильтр (`name=="country"`, `mode=="accept"`) → CSV в `stream.geo_filters`. Не rais-ит на кривых/отсутствующих полях (оставляет прежнее значение). `landings`-потоки не трогают эти поля.
  10. **Fetch All from KT (`POST /campaigns/fetch-all` → JSON-сводка):**
      * `GET /campaigns`, затем для каждой кампании `GET /campaigns/{id}/streams` (с офферами).
      * Кампании нет локально (по `keitaro_id`) → создать (keitaro_id, name, alias, geo=[], `is_dirty=False`, `is_deleted=False`) + потоки (keitaro_id, name, position, schema, `is_dirty=False`) + офферы (active, `current=synced=share`, `synced_status=active`).
      * Кампания есть локально и она **чистая** (не `is_deleted`, не dirty) → обновить потоки/офферы (те же правила, что `fetch_streams`).
      * Есть несохранённые правки (`is_dirty`) или `is_deleted` → НЕ перезаписывать, пропустить (засчитать в skipped).
      * Вернуть `{campaigns_fetched, streams_fetched, campaigns_skipped}`. 404 по одной кампании пропускается без ошибки. Любая другая ошибка Keitaro → `502` (redacted).

> **Логирование ID:** ни ответ API, ни сообщение об ошибке сервиса не ссылаются на внутренний локальный `stream.id` (PK). Где нужна человеко-читаемая метка — `stream.name` + позиция + keitaro_id: `f'"{stream.name}" (POS {stream.position}, KT #{stream.keitaro_id})'` или `'... (POS n, DRAFT)'`, если `keitaro_id is None`.

---

## 3. Дизайн-система Frontend (стиль `TelegramHubRouter`)
* **Стек:** React + TypeScript + TailwindCSS.
* **Палитра:**
  * Фон страницы: `#0A0A0A`
  * Карточки/панели: `#111111`, граница `1px solid #1F1F1F`, `rounded-xl`
  * Инпуты и строки таблиц: `#161616`, граница `#262626`
  * Акцентный изумрудно-зелёный: `#10B981` / `#34D399` (плашки с полупрозрачным фоном `rgba(16, 185, 129, 0.12)`)
  * Dirty State (несохранённые изменения): янтарный `#F59E0B` (`border-amber-500/40`, бейдж `UNSYNCED CHANGES`)
  * Удалённые (`removed`) офферы: приглушённый серый `#141414`, текст `#6B7280`
* **Типографика:** заголовки секций в `UPPERCASE` (`text-xs font-semibold tracking-wider text-gray-400` с иконкой слева), числа/ID/проценты/логи в `font-mono`.
* **Компоновка:**
  * **Верхний бар:** логотип `KeitaroWrapper`, центральный бейдж статуса API (`● Connected` / `● Disconnected`), кнопка-ссылка на GitHub (`https://github.com/ciperv/adrobot-pet`).
  * **Левая колонка (~35%):** карточка `NEW CAMPAIGN` (Name, Geo, Offer с автокомплитом, сворачиваемый блок Advanced + кнопка `Create Campaign`), селектор кампании + `Fetch Streams from KT`, и живой терминал `ACTIVITY CONSOLE` с таймстемпами `[HH:MM:SS]` и кнопкой `Clear`.
  * **Правая колонка (~65%):** редактор потоков (карточки потоков с индикацией `dirty`, кнопки `Push to KT` и `Cancel`, таблица активных офферов с инпутом `Share %`, кнопкой `Pin`, кнопкой `Remove`, и секция удалённых офферов с кнопкой `Bring Back`).

---

## 4. Стандарты качества и Git-гигиена
* В коде не должно быть неиспользуемых импортов, заглушек `TODO` или захардкоженных ключей.
* Git в системе уже глобально настроен — не менять `user.name` и `user.email`.
* Использовать ветку `main` как основную.
* `.gitignore` должен строго исключать `.env`, `.env.*` (кроме `.env.example`), `.venv/`, `venv/`, `__pycache__/`, `node_modules/`, `dist/`, логи.
* **Запрет на самостоятельный `git push`:** никто из агентов не выполняет `git push` без явного разрешения пользователя после финального отчёта.