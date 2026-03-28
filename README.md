# AI Studio Bot — USDT (TRC20) / Railway

Telegram-бот для монетизации:

- 🎭 Аватары / логотипы (через OpenAI Images)
- 🧠 Промты
- 🤖 ИИ-ответы
- 🌍 Переводчик
- 📦 Описание товаров
- 📣 Посты для канала
- 👤 Резюме / КП
- 📂 Галерея (только для подписчиков)
- 💳 Подписки: Starter / Creator / Studio (USDT)
- 👥 Реферальная программа
- 🛠 Админ-панель в Telegram + web-админка (/admin), /give_sub
- 🛡 Антиспам

Подписки:

- Starter — **9.99 USDT/мес**
- Creator — **14.99 USDT/мес**
- Studio — **24.99 USDT/мес**

Оплата: **USDT (TRC20)** через @CryptoBot.

## Структура

- `bot.py` — основной код бота
- `requirements.txt` — зависимости
- `.env.example` — пример настроек (включая `ADMIN_PANEL_TOKEN` для web-админки)

## Быстрый старт (локально)

```bash
python -m venv venv
venv\Scripts\activate  # Windows
pip install -r requirements.txt

copy .env.example .env  # и заполнить переменные
python bot.py
```

## Деплой на Railway

1. Залить эту папку в GitHub репозиторий.
2. На Railway: New Project → Deploy from GitHub.
3. В Variables добавить:

- `TELEGRAM_BOT_TOKEN`
- `OPENAI_API_KEY`
- `ADMIN_ID`
- `PAYMENT_PROVIDER_TOKEN`

4. Команда запуска: `python bot.py`.

### Web-админка

После запуска доступна защищённая страница:

- `GET /admin?token=ADMIN_PANEL_TOKEN`

Показывает:
- кол-во пользователей
- подписки (всего/активные)
- кол-во работ
- последние зарегистрированные пользователи

Все запросы к OpenAI идут напрямую с Railway.
