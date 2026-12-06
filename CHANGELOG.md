# Changelog

## 1.0.0 — Authentication & Release

- Учётные записи и серверные сессии, миграция 0007_auth.
- Argon2id, JWT, login/register/logout, Bearer API, защищённая cookie с CSRF-контролем.
- Роли player/admin и проверки владения приватными ресурсами на API.
- Авторизация WebSocket, фильтрация приватных событий и сигналов рынка, отзыв сессии.
- Redis rate limiter, создание администратора и привязка старых профилей CLI.
- Vue: форма входа и регистрации, восстановление сессии, выход, закрытый admin-раздел, очистка состояния при смене сессии.
- Авторизация внешнего Achievement bridge.
- CI с миграциями, backend/frontend тестами, browser smoke и архивом источников по version tag.
- Актуальные README, SECURITY, инструкции обновления с сохранением данных.

## 0.8.0 — Frontend
Vue, TypeScript, Pinia, Vite, Nginx, интерфейсы экономики/инвентаря/крафта, live-состояние.

## 0.7.0 — Events & WebSocket
Outbox, Redis Pub/Sub, WebSocket, история, Achievement Alert bridge.

## 0.6.0 — Background Workers
Celery worker и beat, автоматическое завершение крафтов, leases и retry.

## 0.5.0 — Crafting
Рецепты, резервирование материалов, завершение/отмена заданий, исправление autoflush.

## 0.4.0 — Marketplace
Лоты, частичные покупки, резервы, транзакционные расчёты и отмена.

## 0.3.0 — Economy
Валюты, кошельки, переводы, ledger и идемпотентность.

## 0.2.0 — Inventory
Слоты, стопки, склад, перемещение ресурсов, проверка вместимости.

## 0.1.0 — Foundation
FastAPI, PostgreSQL, Alembic, Docker Compose, игроки, каталог.
