# Vaultforge — Inventory & Economy Engine

**v0.8.0 Frontend** — восьмой этап разработки виртуальной многопользовательской экономики. Цель проекта — построить надёжный backend с инвентарями, рынком, кошельками, крафтом и событиями, а не просто набор CRUD-эндпоинтов.

Реализованы инфраструктура, PostgreSQL, миграции, health checks, атомарное создание игрока, каталог предметов, операции со стопками, виртуальные валюты, кошельки, переводы и журнал с идемпотентностью. Рынок поддерживает резервирование предметов, частичные покупки, отмену лотов, атомарные платежи и повтор безопасных запросов. Crafting Engine поддерживает неизменяемые рецепты, пакетное производство, резервирование ингредиентов, завершение и отмену заданий. Celery worker автоматически завершает крафт; Beat инициирует сканирование; Redis передаёт сообщения. Domain Events сохраняются атомарно в transactional outbox, публикуются через Redis и передаются клиентам по WebSocket. Vue-панель подключена к реальному API и WebSocket: обзор, инвентари, кошельки, рынок, крафт, журнал и подготовка данных.

## Стек

- Python 3.12
- FastAPI, Pydantic Settings
- PostgreSQL 17, SQLAlchemy 2.x (asyncpg), Alembic
- Redis 7, Celery 5 (worker + beat)
- Vue 3, TypeScript, Pinia, Vue Router, Axios, Vite, Nginx
- Docker Compose
- pytest, pytest-asyncio

## Быстрый старт (Windows, PowerShell)

Установите и запустите Docker Desktop либо другую среду Docker Engine + Compose.

В корне проекта:

~~~powershell
Copy-Item .env.example .env
~~~

Замените пример пароля PostgreSQL в .env на собственный. Если у вас уже есть другой локальный PostgreSQL на 5432, оставьте выбранный для Vaultforge внешний порт 5433. API использует внешний порт 8001. Frontend по умолчанию на 8080. Внутри Docker PostgreSQL остаётся на 5432, Uvicorn на 8000, Nginx на 80.

~~~powershell
docker compose up -d db redis
docker compose ps
docker compose build api frontend
docker compose run --rm api python -m alembic upgrade head
docker compose up -d api worker beat frontend
~~~

После запуска:

| Адрес | Назначение |
| --- | --- |
| http://127.0.0.1:8080 | Vue-панель Vaultforge |
| http://127.0.0.1:8001/docs | Swagger UI |
| http://127.0.0.1:8001/health/live | Процесс API работает |
| http://127.0.0.1:8001/health/ready | Проверка соединения с PostgreSQL |

Readiness проверяет доступность БД, но не заменяет проверку миграции.

~~~powershell
docker compose run --rm api python -m alembic current
docker compose run --rm api python -m alembic check
~~~

`current` должен показать `0006_domain_events (head)`. При соответствии моделей и схемы `check` не должен обнаруживать новых операций миграции.

Не запускайте auto-create таблиц и не генерируйте повторно первую миграцию. Для изменений схемы создавайте новые миграции.

## Первый вертикальный сценарий

### Создание игрока

POST /api/v1/players

~~~json
{
  "username": "artemiy_01"
}
~~~

Ответ 201 содержит UUID игрока, его имя, дату создания и идентификатор автоматически созданного инвентаря:

~~~json
{
  "id": "00000000-0000-4000-8000-000000000001",
  "username": "artemiy_01",
  "created_at": "2026-12-05T12:00:00Z",
  "inventory": {
    "id": "00000000-0000-4000-8000-000000000002",
    "kind": "bag",
    "capacity": 20
  }
}
~~~

UUID и время в примере демонстрационные. Техническое имя игрока ограничено 3–32 символами: строчные латинские буквы, цифры и подчёркивание.

Повторный запрос с тем же username должен вернуть HTTP 409, а не создать второго игрока или второй инвентарь.

GET /api/v1/players/{player_id} возвращает созданный профиль. Несуществующий UUID — HTTP 404.

### Проверка PostgreSQL

~~~powershell
docker compose exec db psql -U vaultforge -d vaultforge -c "\dt"
docker compose exec db psql -U vaultforge -d vaultforge -c "SELECT p.username, i.kind, i.capacity FROM players p JOIN inventories i ON i.player_id=p.id;"
~~~

Ожидаемые таблицы: players, item_templates, inventories, inventory_stacks, currencies, wallets, economy_transactions, ledger_entries, market_listings, market_purchases, market_commands, recipes, recipe_inputs, recipe_outputs, crafting_jobs, crafting_commands, outbox_events и alembic_version.

## Catalog & Inventory API

Рабочие операции v0.2.0:

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | /api/v1/items | Создать шаблон предмета |
| GET | /api/v1/items | Список шаблонов (limit, offset) |
| GET | /api/v1/items/{item_id} | Получить шаблон |
| POST | /api/v1/inventories | Создать warehouse |
| GET | /api/v1/inventories?player_id=UUID | Список инвентарей игрока |
| GET | /api/v1/inventories/{inventory_id} | Инвентарь и стопки |
| POST | /api/v1/inventories/{inventory_id}/add | Добавить предметы атомарно |
| POST | /api/v1/inventories/{inventory_id}/remove | Удалить количество из одного слота |
| POST | /api/v1/inventories/{inventory_id}/move | Переместить или разделить/объединить стопку |

Документация и JSON-примеры для проверки: [UPDATE-v0.2.0.md](UPDATE-v0.2.0.md).

Для Inventory Engine в v0.2.0 использована стартовая схема v0.1.0; в v0.3.0 добавлена отдельная миграция экономики. Все изменения слотов проходят через Inventory Service, который блокирует родительские инвентари в стабильном порядке.

## Economy API

Префикс /api/v1/economy:

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | /currencies | Создать валюту |
| GET | /currencies | Список валют |
| POST | /wallets | Открыть кошелёк игрока |
| GET | /wallets?player_id=UUID | Кошельки игрока |
| GET | /wallets/{wallet_id} | Баланс и версия кошелька |
| GET | /wallets/{wallet_id}/ledger | Журнал кошелька, с limit/offset |
| POST | /credit | Выпустить валюту в кошелёк |
| POST | /debit | Списать валюту |
| POST | /transfer | Атомарный перевод между кошельками |
| GET | /transactions/{transaction_id} | Сохранённая квитанция |

Вызовы изменения баланса обязаны передавать idempotency_key (UUID). Повтор успешной операции с тем же ключом и параметрами возвращает HTTP 200 и replayed=true, первая операция возвращает HTTP 201 и replayed=false. Использование ключа с другой суммой либо другими кошельками возвращает 409.

Подробнее о миграции и сценариях: [UPDATE-v0.3.0.md](UPDATE-v0.3.0.md).

## Marketplace API

Префикс /api/v1/marketplace:

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | /listings | Выставить предметы из одного слота |
| GET | /listings | Лоты (status, item_template_id, seller_player_id, limit, offset) |
| GET | /listings/{listing_id} | Текущее состояние лота |
| POST | /listings/{listing_id}/buy | Частичная или полная покупка |
| POST | /listings/{listing_id}/cancel | Вернуть оставшиеся предметы продавцу |
| GET | /purchases/{purchase_id} | Квитанция покупки |

При размещении предметы удаляются из исходной стопки и резервируются в лоте. При покупке предметы поступают покупателю, виртуальная валюта переводится продавцу, а остаток лота обновляется в общей транзакции. При отмене оставшиеся предметы возвращаются в выбранный инвентарь продавца; если места недостаточно, вся отмена откатывается.

Команды list/buy/cancel требуют UUID idempotency_key, общий для всех трёх типов рыночных команд. Повтор возвращает исходную квитанцию с replayed=true; для актуального состояния используется GET /listings/{listing_id}. Повтор той же команды с изменёнными параметрами возвращает 409.

Сценарии, команды миграции и проверки: [UPDATE-v0.4.0.md](UPDATE-v0.4.0.md).

## Crafting API

Префикс /api/v1/crafting:

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | /recipes | Создать неизменяемый рецепт |
| GET | /recipes | Список рецептов (limit, offset) |
| GET | /recipes/{recipe_id} | Рецепт с ингредиентами и результатами |
| POST | /jobs | Запустить пакетное производство, резервируя ингредиенты |
| GET | /jobs | Задания (player_id, status, ready_only, limit, offset) |
| GET | /jobs/{job_id} | Актуальное состояние задания |
| POST | /jobs/{job_id}/complete | Выдать результат после ready_at |
| POST | /jobs/{job_id}/cancel | Вернуть зарезервированные ингредиенты |
| GET | /queue | Состояние долговременного расписания в БД |

Задания имеют состояния pending, completed, cancelled. Готовое к получению задание всё ещё pending, пока не завершено. PostgreSQL хранит started_at и ready_at, время старта рассчитывается после блокировки и резервирования. Завершение и отмена атомарно записывают ресурсы, меняют статус и фиксируют ответ команды. При заполненном инвентаре ресурсы не теряются: задание остаётся pending, можно освободить место или выбрать другой собственный инвентарь.

Рецепт нельзя изменять или удалять через API — для новой версии создаётся новый код. Размер пакета 1–100, время задания до 24 часов, количество каждого вида материала в пакете до 1 000 000. Крафт использует обычные UUID-ключи идемпотентности для start/complete/cancel. Снимки успешных ответов сохраняются независимо от последующих изменений состояния. Команды завершения/отмены возвращают 200, новая команда старта — 201, повтор старта — 200.

В этой версии worker автоматически завершает готовые задания. Ручной REST-вызов остаётся доступен. Подробный сценарий исходной ручной версии: [UPDATE-v0.5.0.md](UPDATE-v0.5.0.md). Для ручного прохождения остановите worker и beat.

## Background Workers

Docker Compose запускает пять сервисов: db, redis, api, worker, beat. Worker и Beat используют тот же локальный образ, что API. Redis доступен только внутри Docker-сети; данные PostgreSQL и Redis используют разные именованные тома. API не зависит от Redis при запуске и не публикует задачу в рамках REST-команды.

Beat по умолчанию каждые 5 секунд ставит задачу сканирования. Сканер выбирает не более 16 готовых заданий через FOR UPDATE SKIP LOCKED, назначает токен и lease на 120 секунд и фиксирует транзакцию перед публикацией. Worker вызывает тот же Crafting Service с детерминированным UUID-ключом. Успешная выдача, статус и очистка lease фиксируются вместе.

Поля GET /jobs/{id}: next_attempt_at, auto_attempts (число назначений, включая потерянные сообщения), last_auto_error. GET /queue показывает pending, waiting, due, leased, retry_waiting. Это статистика PostgreSQL, а не Redis-очереди и не признак, что worker жив. Полный инвентарь сохраняет pending-задание и назначает новую попытку через 10, 20, 40, 80, 160, затем 300 секунд. Недоступность Redis/worker не уничтожает задания.

~~~powershell
docker compose ps
docker compose exec redis redis-cli ping
docker compose exec worker celery -A app.workers.celery_app:celery_app inspect ping --timeout=10
docker compose logs -f worker beat
~~~

Не запускайте несколько экземпляров Beat; сканеры и worker могут работать параллельно.

Подробнее об обновлении, остановке процессов, миграциях и проверке восстановления: [UPDATE-v0.6.0.md](UPDATE-v0.6.0.md).

## Domain Events / WebSocket

Новый префикс /api/v1/events:

| Метод | Путь | Назначение |
| --- | --- | --- |
| GET | /api/v1/events | История (player_id, event_type, limit, offset) |
| GET | /api/v1/events/queue | Состояние очереди outbox |
| WS | /api/v1/events/ws | Поток live-событий (необязательный player_id) |

Все новые доменные события имеют UUID id, schema_version=1, event_type, aggregate_type/id, player_ids, payload и occurred_at. Запись outbox атомарна с игровой операцией; replay идемпотентной команды не записывает повторное событие. Relay в Celery раз в 2 секунды назначает небольшую партию записей через SKIP LOCKED и finite lease, публикует JSON в Redis Pub/Sub и после успешного PUBLISH помечает запись опубликованной. Повторная публикация может доставить тот же id; подписчики должны быть идемпотентны.

WebSocket отправляет ready/resync_required, event и heartbeat. Подписка по player_id фильтрует личные события, но изменения рынка общие для всех. Фильтр не является авторизацией. Поток live-only: на ready/reconnect/resync_required загрузите актуальное состояние из REST API; не используйте поток как журнал, гарантирующий полный порядок. GET /events хранит историю и включает ожидающие публикации записи, но offset не является курсором доставки.

Существует опциональный адаптер Achievement Alert: `python -m app.integrations.achievement_bridge` (запуск с хоста из backend, venv и ACHIEVEMENT_API_KEY). Он переводит crafting.completed и marketplace.purchased в пользовательские достижения. Не требует изменения Achievement Alert. Доставка адаптера best-effort, не гарантирована офлайн и не повторяется после неоднозначного HTTP-ответа. Встроенная база Vaultforge не зависит от адаптера.

Подробнее: [UPDATE-v0.7.0.md](UPDATE-v0.7.0.md).

## Frontend v0.8.0

Откройте http://127.0.0.1:8080. Выберите существующего игрока или создайте нового в «Подготовке данных». GET /api/v1/players (limit/offset) — новый endpoint для переключателя профилей; дополнительная миграция не нужна.

- Обзор: реальные показатели инвентаря, кошельков, заданий и лотов.
- Инвентарь: слоты, выбор стопки, перемещение и списание.
- Кошельки: балансы, последние 100 проводок, перевод другому игроку.
- Рынок: активные предложения, свои лоты, частичная покупка и отмена.
- Мастерская: рецепты, проверка материалов, batch_size, таймер, задания и ручная выдача/отмена.
- Журнал: последние 100 записей, live feed текущей сессии, статусы outbox.
- Подготовка: создание игрока, предметов, склада, валют, кошельков, выдача ресурсов, credit/debit и конструктор рецептов.

Nginx направляет /api и /health к FastAPI, включая Upgrade WebSocket. Приложение использует один origin, CORS не нужен. При live-событии Pinia инвалидирует снапшот, а не применяет произвольные delta. Восстанавливает поток после disconnect, обновляет данные при focus и раз в 15 секунд. При неизвестном результате идемпотентной команды можно вручную повторить то же тело и ключ в рамках текущей вкладки. Неидемпотентные команды никогда не повторяются автоматически.

Локальная разработка (Node 22.12+ или 24, API работает на 8001):
~~~powershell
cd frontend
npm ci
npm run dev
~~~
Открыть http://127.0.0.1:5173. Если API имеет другой внешний порт, задайте VITE_API_TARGET перед dev-запуском. Vite proxy и Nginx proxy сохраняют одинаковые пути API.

~~~powershell
npm run test
npm run build
~~~

Подробности: [UPDATE-v0.8.0.md](UPDATE-v0.8.0.md).

## Автоматические тесты

Образ API на этом этапе является development-образом и включает тестовые зависимости.

Быстрые тесты без записи в БД:

~~~powershell
docker compose run --rm api python -m pytest -m "not integration" -v
~~~

Интеграционные тесты запускаются только на **отдельной тестовой БД**. Worker/Beat должны оставаться подключёнными к основной БД, либо быть остановлены для тестов; не запускайте их на тестовой БД одновременно с тестами. При первом запуске один раз создайте её:

~~~powershell
docker compose exec db createdb -U vaultforge vaultforge_test
~~~

Если база уже существует, повторно создавать её не требуется. Примените миграции к тестовой БД:

~~~powershell
docker compose run --rm -e POSTGRES_DB=vaultforge_test api python -m alembic upgrade head
docker compose run --rm -e POSTGRES_DB=vaultforge_test api python -m pytest -m integration -v
~~~

Тесты игроков, инвентаря, экономики, рынка, крафта и worker проверяют атомарность, конфликт имён, распределение стопок, транзакционные переводы, журнал, защиту от повторных запросов, резервирование и частичную продажу, откат неудачного платежа конкурентные покупки, атомарное резервирование нескольких материалов, срок готовности, откат при нехватке места, гонку завершения и отмены, повторное назначение просроченных lease, fencing-токены и backoff, атомарность outbox и повтор публикации. Они используют транзакции с откатом или очищают только собственные синтетические записи. Интеграционные тесты пропускаются, если имя БД не заканчивается на _test. Это не замена выделенной тестовой инфраструктуре: всегда используйте именно vaultforge_test.

## Локальная разработка без контейнера API

Если предпочитаете VS Code и venv на компьютере, оставьте контейнер БД:

~~~powershell
docker compose up -d db
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
~~~

Перед этим остановите контейнер api, если он занимает порт 8001:

~~~powershell
docker compose stop api
~~~

Приложение читает .env из корня проекта. В Docker настройки подключения передаются переменными окружения с внутренним адресом db:5432.

После изменения кода пересоберите общий образ: `docker compose build api`, затем `docker compose up -d --force-recreate api worker beat`. Если изменена схема, сначала остановите эти три процесса и примените миграции.

## Остановка

~~~powershell
docker compose stop
~~~

Не используйте docker compose down -v для обычной остановки: он удаляет именованный том с данными PostgreSQL.

## Архитектура

Подробнее: [ARCHITECTURE.md](ARCHITECTURE.md).

~~~text
backend/
├── app/
│   ├── api/health.py
│   ├── core/config.py
│   ├── db/base.py
│   ├── db/session.py
│   ├── db/models.py
│   ├── modules/
│   │   ├── players/
│   │   │   ├── models.py
│   │   │   ├── schemas.py
│   │   │   ├── service.py
│   │   │   └── router.py
│   │   ├── catalog/  # models, schemas, service, router
│   │   ├── inventory/  # models, schemas, domain, service, router
│   │   ├── economy/  # models, schemas, domain, service, router
│   │   ├── marketplace/  # models, schemas, domain, service, router
│   │   ├── crafting/  # models, schemas, domain, service, router
│   │   └── events/  # domain, model, service, relay, websocket, router
│   ├── workers/  # celery_app, tasks, events_tasks, dispatch, runtime, domain
│   ├── integrations/  # optional Achievement Alert bridge
│   └── main.py
├── alembic/
│   ├── env.py
│   └── versions/
│       ├── 0001_foundation.py
│       ├── 0002_economy.py
│       ├── 0003_marketplace.py
│       ├── 0004_crafting.py
│       ├── 0005_background_workers.py
│       └── 0006_domain_events.py
└── tests/
~~~

Vue-проект находится в frontend/ (src/api, src/stores, src/views, src/components, src/lib; Dockerfile и nginx.conf). Локальный MVP ещё не содержит аутентификации и контроля доступа. Не публикуйте API, PostgreSQL или Redis в интернет. Все предметы и валюты в проекте вымышленные.
