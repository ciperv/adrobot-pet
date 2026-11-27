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
   * `keitaro_id: int` (уникальный ID кампании в Keitaro, indexed)
   * `name: str`
   * `alias: str | None`
   * `geo: list[str]` (JSONB / JSON массив кодов стран, например `["MX", "AU", "RO"]`)
   * `domain_id: int | None`, `group_id: int | None`, `traffic_source_id: int | None`
   * `created_at: datetime`
2. **`Stream`:**
   * `id: int` (локальный PK)
   * `campaign_id: int` (FK $\rightarrow$ `Campaign.id`, `ondelete="CASCADE"`)
   * `keitaro_id: int` (уникальный ID потока в Keitaro)
   * `name: str`
   * `position: int` (`1` или `2`)
   * `schema: str` (`"redirect"` или `"landings"`)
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

### Модуль 1: «Создаватор» кампаний (`POST /api/v1/campaigns`)
* **Входные данные:** `name: str`, `geo: str` (строка кодов стран через запятую, например `"MX,AU,RO"` $\rightarrow$ парсится в `["MX", "AU", "RO"]`), `offer_id: int`, опционально `domain_id`, `group_id`, `traffic_source_id`.
* **Дефолты:** Если `domain_id`, `group_id` или `traffic_source_id` не переданы, автоматически найти через Keitaro API домен `in.posdk.xyz`, группу `FORTESTS` и источник `FORTESTS` (или взять первый доступный из справочников).
* **Последовательность создания в Keitaro API:**
  1. Создать кампанию (`POST /admin_api/v1/campaigns`): `type = "position"`, `cost_type = "CPC"`, `cost_value = 0`, `cost_auto = True`, плюс `domain_id`, `group_id`, `traffic_source_id`.
  2. Создать **Поток 1** (`POST /admin_api/v1/streams`, `position = 1`): фильтр `country` в режиме `accept` со списком стран из `geo`; действие — редирект (`schema = "redirect"`, `action_type = "http"`) на `https://google.com`.
  3. Создать **Поток 2** (`POST /admin_api/v1/streams`, `position = 2`): без гео-фильтров, `schema = "landings"`, привязать выбранный `offer_id` с `share = 100`.
  4. Сохранить кампанию, оба потока (`is_dirty = False`) и оффер в локальную БД (`synced_share = 100`, `current_share = 100`, `status = "active"`, `synced_status = "active"`).

### Модуль 2: «Редактор» и двусторонняя синхронизация
Редактор работает с локальным состоянием в БД (черновик) и синхронизирует его с Keitaro по кнопкам:

* **Математика весов (`share_calculator.py`):**
  * Сумма `current_share` всех `active` офферов в потоке всегда равна `100` (если есть хотя бы 1 активный оффер).
  * Закреплённые офферы (`is_pinned == True`) сохраняют свой вес неизменным.
  * Оставшийся процент (`100 - sum(pinned)`) перераспределяется между незакреплёнными (`is_pinned == False`) активными офферами; остаток от округления компенсируется на последнем незакреплённом оффере, чтобы сумма строго равнялась `100`.
  * Обработать краевые случаи: деление на 0, попытка закрепить все офферы с суммой $\neq 100$, ручной ввод веса больше доступного лимита (`100 - sum(other_pinned)`).
* **Операции редактора:**
  1. **Add Offer:** добавляет оффер (или восстанавливает из `removed` в `active`), пересчитывает веса, ставит `stream.is_dirty = True`.
  2. **Remove Offer:** мягкое удаление — переводит в `status = "removed"`, `current_share = 0`, `is_pinned = False`, перераспределяет вес среди оставшихся `active`, ставит `stream.is_dirty = True`.
  3. **Bring Back:** возвращает оффер из `removed` в `active`, пересчитывает веса, ставит `stream.is_dirty = True`.
  4. **Cancel:** откатывает изменения потока к `synced_*` (`current_share = synced_share`, `status = synced_status`; записи с `synced_status == None`, добавленные локально и ни разу не пушившиеся в KT, удаляются), сбрасывает `stream.is_dirty = False`.
  5. **Push to KT:** отправляет `active` офферы с `current_share` в Keitaro (`PUT /admin_api/v1/streams/{keitaro_stream_id}`), обновляет `synced_share = current_share`, `synced_status = status`, ставит `stream.is_dirty = False`.
  6. **Fetch Streams from KT:** запрашивает актуальные потоки кампании из Keitaro (`GET /admin_api/v1/campaigns/{keitaro_campaign_id}/streams`):
     * Существующие в KT офферы обновляет/создаёт как `active` (`synced_share = current_share = share_from_kt`).
     * Офферы, которые в локальной БД были `active`, но пропали из ответа KT (удалены вручную в админке), переводит в `status = "removed"`, `synced_status = "removed"`, `current_share = 0`, `synced_share = 0`.
     * Сбрасывает `stream.is_dirty = False`.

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