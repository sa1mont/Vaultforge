# Vaultforge — Inventory & Economy Engine

**v1.0.0 · Authentication & Release**

Многопользовательская виртуальная экономика с инвентарями, валютами, рынком, крафтом и событиями в реальном времени. Проект демонстрирует транзакционную целостность, конкурентные операции, идемпотентность, фоновые задания, transactional outbox, авторизацию и полноценный Vue-интерфейс.

> Это первая законченная функциональная версия для локального запуска и демонстрации. Перед размещением в интернете выполните требования [SECURITY.md](SECURITY.md).

## Возможности

- Игроки: профиль, автоматическое создание сумки, отдельная учётная запись.
- Каталог: шаблоны, редкость, максимальный размер стопки, JSONB-атрибуты.
- Инвентари: сумка и склад, добавление администратором, перемещение и удаление предметов, проверка вместимости и блокировки строк.
- Экономика: виртуальные валюты, кошельки, переводы, журнал операций, идемпотентность; выпуск и списание средств администратором.
- Рынок: резервирование ресурсов, частичные покупки, атомарные расчёты, отмена лотов.
- Крафт: рецепты, резерв ингредиентов, время изготовления, пакетный запуск, повтор при заполненном инвентаре, автоматическое завершение в Celery.
- События: transactional outbox, Redis Pub/Sub, WebSocket, журнал событий, восстановление снапшота после reconnect.
- Интерфейс: dashboard, инвентари, кошельки, рынок, крафт и активность; закрытая административная панель.
- Auth: Argon2id, JWT, отзываемые сессии в PostgreSQL, роли player/admin, серверная проверка владельца, ограничение попыток входа через Redis.

## Стек и архитектура

Python 3.12 · FastAPI · SQLAlchemy async · PostgreSQL 17 · Alembic · Redis 7 · Celery 5 · Vue 3 · TypeScript · Pinia · Vite · Nginx · Docker Compose · pytest · GitHub Actions.

~~~mermaid
flowchart LR
    UI[Vue browser] -->|REST + WebSocket| N[Nginx]
    N --> API[FastAPI modular monolith]
    API --> DB[(PostgreSQL)]
    API <--> R[(Redis)]
    Beat[Celery Beat] --> R
    R --> Worker[Celery Worker]
    Worker --> DB
    Worker --> R
~~~

PostgreSQL — единственный источник истины для остатков, резервов, денежных операций, сессий и истории. Redis — транспорт и временные ограничения. Модули backend разделены по предметным областям. См. [ARCHITECTURE.md](ARCHITECTURE.md).

## Быстрый старт (Windows / PowerShell)

Нужны Docker Desktop (или Engine + Compose) и Python для генерации секрета.

В корне **нового** проекта:

~~~powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"
~~~

В `.env` замените пример `POSTGRES_PASSWORD` на свой пароль и `AUTH_JWT_SECRET` на сгенерированную строку. Не добавляйте этот файл в репозиторий. При изменении портов Vue/API обновите `AUTH_ALLOWED_ORIGINS` точными адресами (scheme, host, port).

~~~powershell
docker compose up -d db redis
docker compose build api frontend
docker compose run --rm api python -m alembic upgrade head
docker compose run --rm api python -m alembic current
docker compose run --rm api python -m alembic check
docker compose run --rm api python -m app.modules.auth.cli create-admin --username admin
docker compose up -d api worker beat frontend
docker compose ps
~~~

CLI попросит дважды ввести пароль (12–128 символов; не отображается). Для уже существующего профиля можно добавить `--player-id UUID`, но только если этот профиль ещё не связан с аккаунтом. Никаких стандартных паролей и автоматического назначения администратора.

| Адрес | Назначение |
|---|---|
| http://127.0.0.1:8080 | Основной интерфейс |
| http://127.0.0.1:8001/docs | Swagger UI |
| http://127.0.0.1:8001/health/live | Health live |
| http://127.0.0.1:8001/health/ready | Соединение с PostgreSQL |

Ожидаемая миграция: `0007_auth (head)`. Readiness проверяет соединение, а не все сервисы и не ревизию миграции.

Порты по умолчанию привязаны к localhost: PostgreSQL 5433 (внутри 5432), API 8001 (внутри 8000), frontend 8080. Redis не публикуется на хост.

## Первые действия

1. Войдите под администратором; в разделе «Подготовка данных» создайте предметы, валюту, рецепты.
2. Зарегистрируйте два обычных аккаунта через форму входа. Регистрация создаёт новый профиль и сумку, но не выдаёт предметы или валюту автоматически. Старые профили привязывает администратор.
3. Администратор выбирает профиль, создаёт кошелёк, выдаёт ресурсы и начисляет виртуальную валюту.
4. Войдите обычным игроком: создайте склад, переместите предметы, выставьте лот или начните крафт.
5. Войдите вторым аккаунтом и купите лот. Проверьте остатки, кошельки и журнал.
6. Убедитесь, что обычному игроку недоступна административная панель и чужие приватные ресурсы.

## Auth и API

Все игровые REST-эндпоинты требуют аутентификацию. Health и документация остаются доступны без аккаунта. Базовый префикс: `/api/v1`.

| Метод и путь | Назначение |
|---|---|
| POST /auth/register | Новый обычный аккаунт и игрок |
| POST /auth/login | Вход через браузер, HttpOnly cookie |
| POST /auth/token | Получение Bearer JWT для CLI / API |
| GET /auth/me | Текущая учётная запись |
| POST /auth/logout | Отзыв текущей серверной сессии |
| POST /auth/admin/accounts | Привязка существующего профиля (admin) |
| GET /players/directory | Имена и ID игроков (без инвентарей) |
| GET /economy/recipients?player_id=UUID | ID кошельков и валюты для переводов |
| WS /events/ws | Авторизованный поток событий |

Логин — 3–32 символа из a–z, 0–9 и подчёркивания; пароль 12–128 символов. Регистрацию можно отключить через `AUTH_ALLOW_REGISTRATION=false`. Сессия по умолчанию действует 120 минут; после истечения — новый вход.

Для Swagger выполните POST /auth/token, передав JSON с username/password, затем нажмите Authorize и вставьте только access_token. Не отправляйте токены в URL, логи, репозиторий или сообщения.

В Vue используется cookie; токен не хранится в localStorage. Браузерные POST с cookie и login/register требуют `X-Vaultforge-CSRF: 1`; Origin проверяется по списку разрешённых адресов. Внешние клиенты отправляют `Authorization: Bearer TOKEN`. WebSocket принимает cookie с разрешённым Origin либо Bearer в заголовке. Вся авторизация ресурсов выполняется сервером, независимо от UI.

- player: свои профили, инвентари, кошельки и операции, торговля и крафт; открытые каталоги, активные лоты и минимальный справочник контрагентов.
- admin: управление игровыми данными, подготовка ресурсов, привязка аккаунтов к старым профилям, очереди/история; создавать admin можно только CLI.
- 401 — нет действующей авторизации; 403 — запрещена роль/область/Origin/CSRF; 404 — ресурс не найден или скрыт по владельцу; 429 — превышен лимит; 503 — недоступен лимитер.

## Проверки

Запустите PostgreSQL и Redis. Создайте выделенную БД для тестов **один раз**, если её ещё нет:

~~~powershell
docker compose exec db createdb -U vaultforge vaultforge_test
docker compose run --rm -e POSTGRES_DB=vaultforge_test api python -m alembic upgrade head
docker compose run --rm -e POSTGRES_DB=vaultforge_test api python -m alembic check
docker compose run --rm -e POSTGRES_DB=vaultforge_test api python -m pytest -q
~~~

Если изменён POSTGRES_USER, используйте своё имя в createdb. Никогда не направляйте интеграционные тесты на рабочую БД.

Frontend локально (Node.js >=22.12):

~~~powershell
cd frontend
npm ci
npm run test
npm run build
python -m pip install playwright
python -m playwright install chromium
python tests/browser_smoke.py
~~~

Smoke-тест проверяет браузерные сценарии с детерминированным mock API, не обращаясь к настоящей БД. Backend integration-тесты используют реальный PostgreSQL. В CI настроены PostgreSQL 17, Redis 7, миграции, backend-тесты, frontend-тесты, build и browser smoke. CI запускается на push/pull_request; source-архив на version tag создаётся только после зелёных jobs. Автоматического деплоя нет.

## Обновления и интеграции

- [CHANGELOG.md](CHANGELOG.md): этапы развития.
- [ARCHITECTURE.md](ARCHITECTURE.md): ADR и решения по транзакциям/событиям.
- [SECURITY.md](SECURITY.md): модель доступа, границы и checklist перед публичным запуском.

Опциональная интеграция Achievement Alert: `backend/app/integrations/achievement_bridge.py`. Старый ключ Achievement Alert остаётся обязательным; новый токен Vaultforge передаётся через `VAULTFORGE_ACCESS_TOKEN`. После истечения сессии получите новый токен. Адаптер не делает гарантированную доставку истории. См. опции `python -m app.integrations.achievement_bridge --help` из backend с установленными зависимостями.

## Структура

~~~text
vaultforge/
├── .github/workflows/ci.yml
├── .env.example
├── docker-compose.yml
├── backend/
│   ├── alembic/versions/
│   ├── app/
│   │   ├── api/ · core/ · db/
│   │   ├── integrations/
│   │   ├── modules/
│   │   │   ├── auth/ · players/ · catalog/ · inventory/
│   │   │   └── economy/ · marketplace/ · crafting/ · events/
│   │   └── workers/
│   └── tests/
├── frontend/
│   ├── src/
│   └── tests/
├── README.md
├── ARCHITECTURE.md
├── CHANGELOG.md
└── SECURITY.md
~~~

## Ограничения

Валюты исключительно виртуальные, реальных платежей нет. Отсутствуют MFA, сброс пароля, refresh tokens, автоматическая очистка всех старых сессий/событий, комиссии и срок действия торговых лотов. Мониторинг production и внешний аудит безопасности ещё предстоят. См. SECURITY.md. Не открывайте текущий HTTP Compose для интернета.
