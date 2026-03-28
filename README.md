# Poker Duo — Telegram Mini App MVP

Простой MVP покерного проекта для Telegram Mini App с минималистичным dark UI и базовой серверной логикой комнат (без полной покерной механики).

## Технологии

- **Backend:** Python 3.11 + FastAPI + SQLite
- **Frontend:** React + Vite + TypeScript
- **Bot:** aiogram 3
- **Хранение:** SQLite (файл базы на диске)

## Структура проекта

```text
.
├── backend/
│   ├── app/
│   │   ├── database.py
│   │   ├── main.py
│   │   ├── models.py
│   │   └── service.py
│   └── requirements.txt
├── bot/
│   └── main.py
├── frontend/
│   ├── src/
│   │   ├── api/
│   │   │   └── client.ts
│   │   ├── components/
│   │   │   └── RoomCard.tsx
│   │   ├── App.tsx
│   │   ├── main.tsx
│   │   ├── styles.css
│   │   ├── telegram.ts
│   │   └── types.ts
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── .env.example
├── README.md
└── requirements.txt
```

## MVP-функционал

- Telegram-бот с кнопкой запуска Mini App (`WebAppInfo`)
- Экран приветствия с кнопкой **«Играть»**
- Лобби:
  - создание стола
  - список столов
  - присоединение к столу
- Стол на 2 игроков
- Экран стола:
  - список игроков
  - статус ожидания второго игрока
  - переключение готовности
  - кнопка **«Начать»**, когда 2 игрока готовы
- Базовая backend-логика:
  - создание комнаты
  - вход в комнату
  - хранение статуса комнаты (`waiting`, `ready_to_start`, `in_progress`)
- Использование Telegram WebApp API на фронтенде

---

## Переменные окружения

Скопируйте `.env.example` в `.env` и заполните значения:

```powershell
Copy-Item .env.example .env
```

Ключевые переменные:

- `BOT_TOKEN` — токен Telegram-бота
- `MINI_APP_URL` — публичный HTTPS URL фронтенда (для Telegram)
- `DB_PATH` — путь к SQLite-файлу
- `FRONTEND_ORIGIN` — origin фронтенда для CORS
- `VITE_API_BASE_URL` — URL backend API для фронтенда

> Для запуска Mini App внутри Telegram нужен **публичный HTTPS** URL фронтенда.

---

## Запуск локально (Windows PowerShell)

### 1) Backend (FastAPI)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
# или: pip install -r requirements.txt
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

Проверка:

- `http://localhost:8000/health`

### 2) Frontend (React + Vite)

```powershell
cd frontend
npm install
npm run dev
```

Frontend будет доступен на:

- `http://localhost:5173`

### 3) Telegram bot (aiogram 3)

В новом окне PowerShell из корня проекта:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python bot/main.py
```

---

## Команды запуска для Windows PowerShell (коротко)

```powershell
# Backend
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload

# Frontend
cd frontend
npm run dev

# Bot
cd ..
python bot/main.py
```

---

## API endpoints (MVP)

- `GET /health`
- `GET /rooms` — список комнат
- `POST /rooms` — создать комнату
- `GET /rooms/{code}` — получить комнату
- `POST /rooms/{code}/join` — войти в комнату
- `POST /rooms/{code}/ready` — изменить ready-статус игрока
- `POST /rooms/{code}/start` — перевести комнату в `in_progress`, если 2 игрока готовы

## Как это работает

1. Пользователь жмёт `/start` у бота.
2. Бот показывает кнопку **«Открыть Poker Mini App»**.
3. Mini App открывается в Telegram.
4. На фронтенде берутся данные пользователя из `Telegram.WebApp.initDataUnsafe.user`.
5. Пользователь создаёт или выбирает стол, backend хранит состояние в SQLite.

## Ограничения MVP

- Нет полной покерной логики (раздача, раунды, ставки и т.д.).
- Нет websocket; обновление комнаты реализовано через периодический опрос.
- Авторизация WebApp init data на backend не валидируется криптографически (для production обязательно добавить).
