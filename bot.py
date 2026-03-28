import os
import logging
import sqlite3
import base64
import io
from datetime import datetime, timedelta

from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, executor, types
from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.utils.exceptions import InvalidQueryID
from aiohttp import web
import requests
from openai import OpenAI

# -------------------- НАСТРОЙКИ --------------------

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0")) or None
ADMIN_PANEL_TOKEN = os.getenv("ADMIN_PANEL_TOKEN")

# Токен Crypto Pay API из @CryptoBot → Crypto Pay → My Apps → API-token
CRYPTOPAY_API_TOKEN = os.getenv("PAYMENT_PROVIDER_TOKEN")

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("Не указан TELEGRAM_BOT_TOKEN в .env")
if not OPENAI_API_KEY:
    raise RuntimeError("Не указан OPENAI_API_KEY в .env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

bot = Bot(token=TELEGRAM_BOT_TOKEN)
dp = Dispatcher(bot)

openai_client = OpenAI(api_key=OPENAI_API_KEY)

DB_PATH = os.getenv("DB_PATH", "bot.db")
CURRENCY_LABEL = "USDT"
SUB_DURATION_DAYS = 30

FREE_DAILY_LIMIT = 2  # бесплатные запросы в день

# -------------------- ТАРИФЫ --------------------

PLANS = {
    "starter": {
        "code": "starter",
        "title": "Starter",
        "price_usdt": 9.0,
        "label": "Starter — личное использование",
        "desc": "Для личных задач, аватаров, картинок, промтов и базовых текстов.",
        "daily_limit": 25,
        "max_works": 80,
        "max_avatars": 20,
    },
    "creator": {
        "code": "creator",
        "title": "Creator",
        "price_usdt": 12.0,
        "label": "Creator — блогеры и фрилансеры",
        "desc": "Для каналов, продающих постов, описаний товаров и резюме.",
        "daily_limit": 120,
        "max_works": 300,
        "max_avatars": 90,
    },
    "studio": {
        "code": "studio",
        "title": "Studio",
        "price_usdt": 19.0,
        "label": "Studio — студии и агентства",
        "desc": "Для SMMA, маркетплейсов, агентств и коммерческих задач.",
        "daily_limit": 500,
        "max_works": 1500,
        "max_avatars": 300,
    },
}

# -------------------- БАЗА ДАННЫХ --------------------

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cur.execute(
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tg_id INTEGER UNIQUE,
        username TEXT,
        first_name TEXT,
        last_name TEXT,
        plan TEXT,
        sub_until TEXT,
        free_used INTEGER DEFAULT 0,
        daily_date TEXT,
        daily_count INTEGER DEFAULT 0,
        created_at TEXT,
        updated_at TEXT
    )
    """
)

cur.execute(
    """
    CREATE TABLE IF NOT EXISTS works (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tg_id INTEGER,
        mode TEXT,
        input_text TEXT,
        output_text TEXT,
        file_id TEXT,
        created_at TEXT
    )
    """
)

cur.execute(
    """
    CREATE TABLE IF NOT EXISTS invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_id INTEGER,
        tg_id INTEGER,
        plan_code TEXT,
        status TEXT,
        created_at TEXT
    )
    """
)

conn.commit()


def get_or_create_user(
    tg_id: int,
    username: str = None,
    first_name: str = None,
    last_name: str = None,
) -> sqlite3.Row:
    cur.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
    row = cur.fetchone()
    if row:
        return row
    now = datetime.utcnow().isoformat()
    cur.execute(
        """
        INSERT INTO users (tg_id, username, first_name, last_name,
                           plan, sub_until, free_used, daily_date, daily_count,
                           created_at, updated_at)
        VALUES (?, ?, ?, ?, NULL, NULL, 0, NULL, 0, ?, ?)
        """,
        (tg_id, username, first_name, last_name, now, now),
    )
    conn.commit()
    cur.execute("SELECT * FROM users WHERE tg_id = ?", (tg_id,))
    return cur.fetchone()


def update_user_basic(tg_id: int, **fields):
    if not fields:
        return
    fields["updated_at"] = datetime.utcnow().isoformat()
    keys = ", ".join(f"{k} = ?" for k in fields.keys())
    values = list(fields.values()) + [tg_id]
    cur.execute(f"UPDATE users SET {keys} WHERE tg_id = ?", values)
    conn.commit()


def has_active_subscription(tg_id: int):
    row = get_or_create_user(tg_id)
    sub_until_str = row["sub_until"]
    plan_code = row["plan"]
    if not sub_until_str or not plan_code:
        return False, None, None
    try:
        sub_until = datetime.fromisoformat(sub_until_str)
    except Exception:
        return False, None, None
    active = sub_until > datetime.utcnow()
    if not active:
        return False, sub_until, plan_code
    if plan_code not in PLANS:
        plan_code = "starter"
    return True, sub_until, plan_code


def prolong_subscription(tg_id: int, plan_code: str, days: int = SUB_DURATION_DAYS):
    if plan_code not in PLANS:
        plan_code = "starter"
    user = get_or_create_user(tg_id)
    now = datetime.utcnow()
    sub_until_str = user["sub_until"]
    if sub_until_str:
        try:
            current_until = datetime.fromisoformat(sub_until_str)
        except Exception:
            current_until = now
    else:
        current_until = now
    if current_until < now:
        current_until = now
    new_until = current_until + timedelta(days=days)
    update_user_basic(tg_id, sub_until=new_until.isoformat(), plan=plan_code)
    return new_until


def reset_or_increment_daily_counter(tg_id: int, plan_code: str):
    row = get_or_create_user(tg_id)
    today = datetime.utcnow().date().isoformat()
    daily_date = row["daily_date"]
    daily_count = row["daily_count"] or 0
    limit = PLANS[plan_code]["daily_limit"]
    if daily_date != today:
        daily_date = today
        daily_count = 0
    if daily_count >= limit:
        update_user_basic(tg_id, daily_date=daily_date, daily_count=daily_count)
        return False, daily_count, limit
    daily_count += 1
    update_user_basic(tg_id, daily_date=daily_date, daily_count=daily_count)
    return True, daily_count, limit


def consume_access(tg_id: int):
    """
    Проверяем, можно ли выполнить запрос:
    - если есть подписка → считаем лимиты по тарифу
    - если нет → считаем бесплатные 2 запроса в день
    """
    sub_active, sub_until, plan_code = has_active_subscription(tg_id)
    if sub_active and plan_code in PLANS:
        ok, used, limit = reset_or_increment_daily_counter(tg_id, plan_code)
        plan = PLANS[plan_code]
        if not ok:
            text = (
                f"⚠️ Достигнут дневной лимит для тарифа <b>{plan['title']}</b>.\n"
                f"Сегодня уже {used}/{limit} запросов.\n\n"
                "Лимит обновится завтра. Если нужны большие объёмы — перейди на более высокий тариф."
            )
            return False, text
        return True, (
            f"✅ Активная подписка: <b>{plan['title']}</b> "
            f"(до {sub_until.strftime('%d.%m.%Y')}).\n"
            f"Сегодня: {used}/{PLANS[plan_code]['daily_limit']} запросов."
        )

    # Бесплатный режим
    row = get_or_create_user(tg_id)
    today = datetime.utcnow().date().isoformat()
    daily_date = row["daily_date"]
    daily_count = row["daily_count"] or 0
    if daily_date != today:
        daily_date = today
        daily_count = 0
    if daily_count >= FREE_DAILY_LIMIT:
        text = (
            "🧪 Бесплатный лимит исчерпан.\n\n"
            "Доступно 2 бесплатные генерации в день.\n"
            "Чтобы убрать ограничения и открыть галерею — оформи любой тариф 💳."
        )
        return False, text
    daily_count += 1
    update_user_basic(tg_id, daily_date=daily_date, daily_count=daily_count)
    return True, f"Бесплатный режим: {daily_count}/{FREE_DAILY_LIMIT} запросов на сегодня."


def save_work(
    tg_id: int,
    mode: str,
    input_text: str = None,
    output_text: str = None,
    file_id: str = None,
):
    """
    Сохраняем работу ТОЛЬКО если у пользователя есть активная подписка.
    У бесплатников работы не пишем в БД, чтобы не забивать её.
    """
    sub_active, _, _ = has_active_subscription(tg_id)
    if not sub_active:
        return
    created_at = datetime.utcnow().isoformat()
    cur.execute(
        """
        INSERT INTO works (tg_id, mode, input_text, output_text, file_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (tg_id, mode, input_text, output_text, file_id, created_at),
    )
    conn.commit()
    cleanup_works_if_needed(tg_id)


def get_user_works(tg_id: int, limit: int = 10):
    cur.execute(
        "SELECT * FROM works WHERE tg_id = ? ORDER BY id DESC LIMIT ?",
        (tg_id, limit),
    )
    return cur.fetchall()


def cleanup_works_if_needed(tg_id: int):
    """
    Ограничиваем количество работ в БД согласно тарифу.
    """
    sub_active, _, plan_code = has_active_subscription(tg_id)
    if not sub_active or plan_code not in PLANS:
        return
    plan = PLANS[plan_code]
    max_works = plan["max_works"]
    cur.execute("SELECT COUNT(*) as c FROM works WHERE tg_id = ?", (tg_id,))
    count = cur.fetchone()["c"]
    if count <= max_works:
        return
    to_delete = count - max_works
    cur.execute(
        "SELECT id FROM works WHERE tg_id = ? ORDER BY id ASC LIMIT ?",
        (tg_id, to_delete),
    )
    rows = cur.fetchall()
    for r in rows:
        cur.execute("DELETE FROM works WHERE id = ?", (r["id"],))
    conn.commit()

# -------------------- Crypto Pay API --------------------

CRYPTOPAY_API_URL = "https://pay.crypt.bot"


def cryptopay_request(method: str, data: dict):
    if not CRYPTOPAY_API_TOKEN:
        raise RuntimeError(
            "Не указан PAYMENT_PROVIDER_TOKEN (Crypto Pay API token) в .env"
        )
    headers = {
        "Content-Type": "application/json",
        "Crypto-Pay-API-Token": CRYPTOPAY_API_TOKEN,
    }
    url = f"{CRYPTOPAY_API_URL}/api/{method}"
    resp = requests.post(url, json=data, headers=headers, timeout=15)
    resp.raise_for_status()
    j = resp.json()
    if not j.get("ok"):
        raise RuntimeError(f"Crypto Pay error: {j}")
    return j["result"]


def create_invoice_usdt(amount: float, description: str, payload: str):
    result = cryptopay_request(
        "createInvoice",
        {
            "asset": "USDT",
            "amount": amount,
            "description": description,
            "payload": payload,
            "allow_comments": False,
            "allow_anonymous": False,
        },
    )
    return result


def get_invoice(invoice_id: int):
    """
    Возвращает ОДИН инвойс в виде dict с полями, включая status.
    Crypto Pay для getInvoices возвращает обёртку:
    {
        "items": [ {...invoice...} ],
        "count": N
    }
    """
    result = cryptopay_request(
        "getInvoices",
        {
            "invoice_ids": [invoice_id],
        },
    )

    items = []

    # Вариант 1: новый формат — dict с items
    if isinstance(result, dict):
        items = result.get("items") or []
    # Вариант 2: на всякий случай, если вдруг придёт list
    elif isinstance(result, list):
        items = result

    if not items:
        # Нет такого инвойса или CryptoPay вернул пусто
        raise RuntimeError(f"Invoice {invoice_id} not found in CryptoPay response: {result}")

    return items[0]


def save_invoice(invoice_id: int, tg_id: int, plan_code: str, status: str):
    created_at = datetime.utcnow().isoformat()
    cur.execute(
        """
        INSERT INTO invoices (invoice_id, tg_id, plan_code, status, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (invoice_id, tg_id, plan_code, status, created_at),
    )
    conn.commit()


def update_invoice_status(invoice_id: int, status: str):
    cur.execute(
        "UPDATE invoices SET status = ? WHERE invoice_id = ?",
        (status, invoice_id),
    )
    conn.commit()


def get_invoice_row(invoice_id: int):
    cur.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,))
    return cur.fetchone()

# -------------------- OPENAI УТИЛИТЫ --------------------


def generate_image_any(prompt: str, size: str = "1024x1024") -> bytes:
    """
    Универсальный генератор изображений: аватары, сцены, любые картинки.
    """
    response = openai_client.images.generate(
        model="gpt-image-1",
        prompt=prompt,
        n=1,
        size=size,
        response_format="b64_json",
    )
    b64 = response.data[0].b64_json
    return base64.b64decode(b64)


def generate_chat_completion(
    system_prompt: str, user_text: str, max_tokens: int = 512
) -> str:
    completion = openai_client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        max_tokens=max_tokens,
    )
    return completion.choices[0].message.content.strip()


def generate_prompt(topic: str) -> str:
    system = (
        "Ты генератор промтов для нейросетей изображений (Midjourney, DALL·E и т.п.). "
        "Отвечай ТОЛЬКО на английском, одним промтом, без пояснений."
    )
    return generate_chat_completion(system, topic, max_tokens=300)


def generate_ai_answer(question: str) -> str:
    system = "Ты дружелюбный и краткий ассистент. Отвечай по делу, без воды."
    return generate_chat_completion(system, question, max_tokens=600)


def translate_text(text: str) -> str:
    system = (
        "Ты переводчик. Если текст на русском — переведи на английский. "
        "Если текст на английском — переведи на русский. Сохраняй смысл и стиль."
    )
    return generate_chat_completion(system, text, max_tokens=400)


def generate_product_description(text: str) -> str:
    system = (
        "Ты пишешь продающие описания товаров для маркетплейсов и досок объявлений. "
        "Структурируй текст блоками: заголовок, ключевые преимущества, характеристики, призыв к действию."
    )
    return generate_chat_completion(system, text, max_tokens=600)


def generate_channel_post(text: str) -> str:
    system = (
        "Ты пишешь посты для Telegram-каналов. Держи баланс между пользой и вовлечением, "
        "используй эмодзи, но не перегибай. Обязательно добавляй призыв к действию в конце."
    )
    return generate_chat_completion(system, text, max_tokens=700)


def generate_resume_or_kp(text: str) -> str:
    system = (
        "Ты помогаешь оформлять резюме, коммерческие предложения и вакансии. "
        "Структурируй текст по блокам, делай его понятным, логичным и продающим."
    )
    return generate_chat_completion(system, text, max_tokens=800)

# -------------------- СОСТОЯНИЕ ПОЛЬЗОВАТЕЛЕЙ --------------------

user_mode = {}  # tg_id -> режим
busy_users = set()  # tg_id, сейчас выполняется запрос
last_request_at = {}  # tg_id -> datetime




def get_admin_stats() -> dict:
    cur.execute("SELECT COUNT(*) as c FROM users")
    users_count = cur.fetchone()["c"]

    cur.execute(
        "SELECT COUNT(*) as c FROM users WHERE plan IS NOT NULL AND sub_until IS NOT NULL"
    )
    subs_count = cur.fetchone()["c"]

    cur.execute("SELECT COUNT(*) as c FROM works")
    works_count = cur.fetchone()["c"]

    cur.execute(
        "SELECT COUNT(*) as c FROM users WHERE sub_until IS NOT NULL AND sub_until > ?",
        (datetime.utcnow().isoformat(),),
    )
    active_subs_count = cur.fetchone()["c"]

    return {
        "users_count": users_count,
        "subs_count": subs_count,
        "active_subs_count": active_subs_count,
        "works_count": works_count,
    }


def get_recent_users(limit: int = 20):
    cur.execute(
        """
        SELECT tg_id, username, first_name, plan, sub_until, created_at
        FROM users
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    )
    return cur.fetchall()


def render_admin_html(stats: dict, users) -> str:
    rows = []
    for user in users:
        username = f"@{user['username']}" if user["username"] else "—"
        first_name = user["first_name"] or "—"
        plan = user["plan"] or "free"
        sub_until = user["sub_until"] or "—"
        created_at = user["created_at"] or "—"
        rows.append(
            f"<tr><td>{user['tg_id']}</td><td>{username}</td><td>{first_name}</td><td>{plan}</td>"
            f"<td>{sub_until}</td><td>{created_at}</td></tr>"
        )

    users_table = "\n".join(rows) or "<tr><td colspan='6'>Пока нет пользователей</td></tr>"

    return f"""
    <!doctype html>
    <html lang="ru">
    <head>
      <meta charset="utf-8" />
      <meta name="viewport" content="width=device-width, initial-scale=1" />
      <title>AI Studio — Admin</title>
      <style>
        body {{ font-family: Arial, sans-serif; margin: 24px; background: #0b1020; color: #e4e8f7; }}
        .cards {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(180px,1fr)); gap: 12px; margin-bottom: 20px; }}
        .card {{ background: #151d36; border: 1px solid #273055; border-radius: 12px; padding: 14px; }}
        .muted {{ color: #9aa7d6; font-size: 12px; }}
        .value {{ font-size: 28px; font-weight: bold; margin-top: 6px; }}
        table {{ width: 100%; border-collapse: collapse; background: #111830; border-radius: 10px; overflow: hidden; }}
        th, td {{ padding: 10px; border-bottom: 1px solid #273055; text-align: left; font-size: 14px; }}
        th {{ background: #151d36; }}
        code {{ background: #1f2a4d; padding: 2px 6px; border-radius: 6px; }}
      </style>
    </head>
    <body>
      <h1>🛠 AI Studio — админ-панель</h1>
      <p class="muted">Открой по ссылке <code>/admin?token=YOUR_ADMIN_PANEL_TOKEN</code>.</p>
      <div class="cards">
        <div class="card"><div class="muted">Пользователей</div><div class="value">{stats['users_count']}</div></div>
        <div class="card"><div class="muted">Подписок (всего)</div><div class="value">{stats['subs_count']}</div></div>
        <div class="card"><div class="muted">Подписок (активных)</div><div class="value">{stats['active_subs_count']}</div></div>
        <div class="card"><div class="muted">Работ в БД</div><div class="value">{stats['works_count']}</div></div>
      </div>
      <h2>Последние пользователи</h2>
      <table>
        <thead><tr><th>TG ID</th><th>Username</th><th>Имя</th><th>Тариф</th><th>Подписка до</th><th>Создан</th></tr></thead>
        <tbody>{users_table}</tbody>
      </table>
    </body>
    </html>
    """


async def admin_http_panel(request):
    if not ADMIN_PANEL_TOKEN:
        return web.Response(
            status=503,
            text=(
                "ADMIN_PANEL_TOKEN не задан. Добавь переменную окружения и открой /admin?token=..."
            ),
        )

    token = request.query.get("token")
    if token != ADMIN_PANEL_TOKEN:
        return web.Response(status=401, text="Unauthorized")

    stats = get_admin_stats()
    users = get_recent_users()
    html = render_admin_html(stats, users)
    return web.Response(text=html, content_type="text/html")


def is_too_fast(tg_id: int, cooldown_sec: int = 3) -> bool:
    now = datetime.utcnow()
    last = last_request_at.get(tg_id)
    if last and (now - last).total_seconds() < cooldown_sec:
        return True
    last_request_at[tg_id] = now
    return False

# -------------------- КЛАВИАТУРЫ --------------------


def main_keyboard(is_admin: bool = False):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(
        KeyboardButton("🎭 Картинка / Аватар"),
        KeyboardButton("🧠 Промт"),
    )
    kb.row(
        KeyboardButton("🤖 ИИ-ответ"),
        KeyboardButton("🌍 Переводчик"),
    )
    kb.row(
        KeyboardButton("📦 Описание товара"),
        KeyboardButton("📣 Пост для канала"),
    )
    kb.row(
        KeyboardButton("👤 Резюме / КП"),
        KeyboardButton("📂 Мои работы"),
    )
    kb.row(
        KeyboardButton("💳 Подписка"),
        KeyboardButton("ℹ️ Помощь"),
    )
    if is_admin:
        kb.row(KeyboardButton("🛠 Админ-панель"))
    return kb


def subscribe_keyboard():
    kb = InlineKeyboardMarkup()
    for code, plan in PLANS.items():
        kb.add(
            InlineKeyboardButton(
                text=f"{plan['title']} — {plan['price_usdt']} {CURRENCY_LABEL}/мес",
                callback_data=f"sub_{code}",
            )
        )
    return kb

# -------------------- ОБРАБОТЧИКИ --------------------


@dp.message_handler(commands=["start"])
async def cmd_start(message: types.Message):
    tg_id = message.from_user.id
    get_or_create_user(
        tg_id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
    )
    is_admin = tg_id == ADMIN_ID
    text = (
        "👋 Привет! Это <b>AI Studio</b> — твой мини-сервис в Telegram для:\n\n"
        "• генерации аватаров и любых картинок\n"
        "• умных промтов для нейросетей\n"
        "• ответов ИИ\n"
        "• переводов\n"
        "• описаний товаров\n"
        "• постов для каналов\n"
        "• резюме и коммерческих предложений\n\n"
        "У бесплатного режима есть лимит, а у подписчиков открывается галерея и повышенные лимиты 🚀"
    )
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=main_keyboard(is_admin=is_admin),
    )


@dp.message_handler(commands=["help"])
async def cmd_help(message: types.Message):
    text = (
        "ℹ️ <b>Помощь по AI Studio</b>\n\n"
        "Выбирай режим кнопками:\n"
        "• 🎭 Картинка / Аватар — опиши, что нужно, и я сгенерирую изображение.\n"
        "• 🧠 Промт — помогу сформулировать промт для других нейросетей.\n"
        "• 🤖 ИИ-ответ — просто задай вопрос.\n"
        "• 🌍 Переводчик — пришли текст на русском или английском.\n"
        "• 📦 Описание товара — дай кратко, что продаёшь.\n"
        "• 📣 Пост для канала — опиши тему поста.\n"
        "• 👤 Резюме / КП — дай вводные, что нужно оформить.\n\n"
        "📂 Галерея работ доступна только у подписчиков.\n"
        "💳 В разделе «Подписка» можно ознакомиться с тарифами."
    )
    await message.answer(text, parse_mode="HTML")


@dp.message_handler(commands=["sub"])
async def cmd_sub(message: types.Message):
    await show_subscription_status(message)


async def show_subscription_status(message: types.Message):
    tg_id = message.from_user.id
    has_sub, sub_until, plan_code = has_active_subscription(tg_id)

    lines = ["💳 <b>Тарифы AI Studio</b>\n"]
    for code, plan in PLANS.items():
        lines.append(
            f"🔹 <b>{plan['title']}</b>\n"
            f"• Цена: {plan['price_usdt']} {CURRENCY_LABEL}/мес\n"
            f"• Лимит: {plan['daily_limit']} запросов/день\n"
            f"• Работ в галерее: до {plan['max_works']}\n"
        )

    if has_sub and plan_code in PLANS:
        plan = PLANS[plan_code]
        lines.append(
            "\n✅ <b>Твоя текущая подписка:</b>\n"
            f"• Тариф: <b>{plan['title']}</b>\n"
            f"• Активна до: <b>{sub_until.strftime('%d.%m.%Y')}</b>\n"
        )
    else:
        lines.append(
            "\n❌ У тебя пока нет активной подписки.\n"
            "Есть 2 бесплатные генерации в день.\n"
            "Для постоянной работы и галереи — выбери тариф ниже 👇"
        )

    await message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=subscribe_keyboard(),
    )


@dp.callback_query_handler(lambda c: c.data.startswith("sub_"))
async def cb_subscribe(callback_query: types.CallbackQuery):
    tg_id = callback_query.from_user.id
    try:
        await callback_query.answer()
    except InvalidQueryID:
        pass

    plan_code = callback_query.data.split("_", 1)[1]
    if plan_code not in PLANS:
        await bot.send_message(tg_id, "Неизвестный тариф. Попробуй ещё раз.")
        return
    plan = PLANS[plan_code]

    if not CRYPTOPAY_API_TOKEN:
        await bot.send_message(
            tg_id,
            "💳 Оплата через Crypto Pay пока не настроена.\n"
            "Напиши админу, чтобы оформить подписку вручную.",
        )
        return

    try:
        invoice = create_invoice_usdt(
            amount=plan["price_usdt"],
            description=f"Подписка AI Studio: {plan['title']} на {SUB_DURATION_DAYS} дней",
            payload=f"sub:{plan_code}:{tg_id}",
        )
    except Exception:
        logging.exception("Ошибка при создании инвойса CryptoPay")
        await bot.send_message(
            tg_id,
            "❌ Не удалось создать счёт на оплату. Попробуй позже или напиши админу.",
        )
        return

    invoice_id = invoice["invoice_id"]
    pay_url = invoice["pay_url"]
    status = invoice["status"]

    save_invoice(invoice_id, tg_id, plan_code, status)

    kb = InlineKeyboardMarkup()
    kb.add(
        InlineKeyboardButton(
            text="🔗 Оплатить в CryptoBot",
            url=pay_url,
        )
    )
    kb.add(
        InlineKeyboardButton(
            text="🔄 Проверить оплату",
            callback_data=f"checkinv_{invoice_id}",
        )
    )

    await bot.send_message(
        tg_id,
        (
            f"💳 <b>{plan['title']}</b> — {plan['price_usdt']} {CURRENCY_LABEL}/мес\n\n"
            "1) Нажми кнопку «Оплатить в CryptoBot» и проведи оплату.\n"
            "2) Потом вернись в этот чат и нажми «Проверить оплату».\n\n"
            "Если что-то пошло не так — напиши админу."
        ),
        parse_mode="HTML",
        reply_markup=kb,
    )


@dp.callback_query_handler(lambda c: c.data.startswith("checkinv_"))
async def cb_check_invoice(callback_query: types.CallbackQuery):
    tg_id = callback_query.from_user.id
    try:
        await callback_query.answer()
    except InvalidQueryID:
        pass

    invoice_id_str = callback_query.data.split("_", 1)[1]
    try:
        invoice_id = int(invoice_id_str)
    except ValueError:
        await bot.send_message(tg_id, "Некорректный номер счёта.")
        return

    row = get_invoice_row(invoice_id)
    if not row:
        await bot.send_message(tg_id, "Счёт не найден. Возможно, он слишком старый.")
        return

    plan_code = row["plan_code"]
    if plan_code not in PLANS:
        plan_code = "starter"
    plan = PLANS[plan_code]

    try:
        invoice = get_invoice(invoice_id)
    except Exception:
        logging.exception("Ошибка при запросе статуса инвойса CryptoPay")
        await bot.send_message(
            tg_id,
            "❌ Не удалось получить статус оплаты. Попробуй ещё раз через минуту.",
        )
        return

    status = invoice["status"]
    update_invoice_status(invoice_id, status)

    if status == "paid":
        new_until = prolong_subscription(tg_id, plan_code)
        await bot.send_message(
            tg_id,
            (
                "🎉 <b>Оплата получена!</b>\n"
                f"Тариф: <b>{plan['title']}</b>\n"
                f"Подписка активна до: <b>{new_until.strftime('%d.%m.%Y')}</b>.\n\n"
                "Теперь доступны повышенные лимиты и галерея работ 📂"
            ),
            parse_mode="HTML",
            reply_markup=main_keyboard(is_admin=(tg_id == ADMIN_ID)),
        )
    elif status in ("active", "pending"):
        await bot.send_message(
            tg_id,
            "🕒 Оплата ещё не завершена. Проверь, что перевод выполнен в CryptoBot, "
            "и попробуй ещё раз через минуту.",
        )
    else:
        await bot.send_message(
            tg_id,
            f"⚠️ Статус счёта: <b>{status}</b>.\n"
            "Если ты уверен, что оплатил, сделай скриншот из CryptoBot и отправь админу.",
            parse_mode="HTML",
        )


@dp.message_handler(lambda m: m.text == "💳 Подписка")
async def btn_subscription(message: types.Message):
    await show_subscription_status(message)


@dp.message_handler(lambda m: m.text == "🎭 Картинка / Аватар")
async def btn_image(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Подожди секунду, предыдущий запрос ещё обрабатывается.")
        return
    user_mode[tg_id] = "image"
    await message.answer(
        (
            "🎭 <b>Режим: Картинка / Аватар</b>\n\n"
            "Опиши, что нужно сгенерировать. Примеры:\n"
            "• реалистичный портрет молодого парня в военной форме, фон природа\n"
            "• медведь на танке с балалайкой, стиль иллюстрации\n"
            "• красивый горный пейзаж на закате, реализм\n"
            "• минималистичный логотип крипто-канала, гексагон, бирюза\n\n"
            "Чем точнее описание — тем лучше результат 🔥"
        ),
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "🧠 Промт")
async def btn_prompt_mode(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Подожди немного перед следующим запросом.")
        return
    user_mode[tg_id] = "prompt"
    await message.answer(
        (
            "🧠 <b>Режим: Промт для нейросети</b>\n\n"
            "Опиши, что ты хочешь получить от генератора изображений, "
            "а я сделаю из этого готовый английский промт."
        ),
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "🤖 ИИ-ответ")
async def btn_chat_mode(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Подожди немного перед следующим запросом.")
        return
    user_mode[tg_id] = "chat"
    await message.answer(
        "🤖 <b>Режим: ИИ-ответ</b>\n\n"
        "Задай любой вопрос, и я отвечу как умный ассистент.",
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "🌍 Переводчик")
async def btn_translate_mode(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Подожди немного перед следующим запросом.")
        return
    user_mode[tg_id] = "translate"
    await message.answer(
        "🌍 <b>Режим: Переводчик</b>\n\n"
        "Пришли текст на русском или английском — я переведу.",
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "📦 Описание товара")
async def btn_product_mode(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Подожди чуть-чуть перед следующим запросом.")
        return
    user_mode[tg_id] = "product"
    await message.answer(
        "📦 <b>Режим: Описание товара</b>\n\n"
        "Напиши, что продаёшь, целевую аудиторию и ключевые особенности товара.",
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "📣 Пост для канала")
async def btn_post_mode(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Немного подождите перед следующим запросом.")
        return
    user_mode[tg_id] = "post"
    await message.answer(
        "📣 <b>Режим: Пост для канала</b>\n\n"
        "Опиши тему поста и цель (продать, рассказать, вовлечь и т.п.).",
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "👤 Резюме / КП")
async def btn_resume_mode(message: types.Message):
    tg_id = message.from_user.id
    if is_too_fast(tg_id):
        await message.answer("⏳ Немного подождите перед следующим запросом.")
        return
    user_mode[tg_id] = "resume"
    await message.answer(
        "👤 <b>Режим: Резюме / КП</b>\n\n"
        "Напиши, что нужно: резюме, коммерческое предложение или вакансия, и основную информацию.",
        parse_mode="HTML",
    )


@dp.message_handler(lambda m: m.text == "📂 Мои работы")
async def btn_my_works(message: types.Message):
    tg_id = message.from_user.id
    sub_active, _, _ = has_active_subscription(tg_id)
    if not sub_active:
        await message.answer(
            "📂 Галерея доступна только подписчикам.\n\n"
            "У бесплатного режима работы не сохраняются, "
            "но ты можешь оформить любой тариф и начать собирать свою студию.",
        )
        return

    works = get_user_works(tg_id, limit=10)
    if not works:
        await message.answer("У тебя пока нет сохранённых работ. Сгенерируй что-нибудь 😊")
        return

    text_lines = ["📂 <b>Твои последние работы</b> (до 10 шт):\n"]
    for w in works:
        created = w["created_at"]
        mode = w["mode"]
        preview = ""
        if mode in ("prompt", "chat", "translate", "product", "post", "resume"):
            out = w["output_text"] or ""
            preview = out[:80] + ("…" if len(out) > 80 else "")
        elif mode == "image":
            preview = "(изображение)"
        text_lines.append(f"• [{created}] {mode}: {preview}")

    await message.answer("\n".join(text_lines), parse_mode="HTML")

    # Отдельно покажем последние 3 картинки
    cur.execute(
        "SELECT * FROM works WHERE tg_id = ? AND mode = 'image' "
        "AND file_id IS NOT NULL ORDER BY id DESC LIMIT 3",
        (tg_id,),
    )
    img_rows = cur.fetchall()
    for w in img_rows:
        fid = w["file_id"]
        if not fid:
            continue
        try:
            await message.answer_photo(fid)
        except Exception:
            continue


@dp.message_handler(lambda m: m.text == "ℹ️ Помощь")
async def btn_help(message: types.Message):
    await cmd_help(message)


@dp.message_handler(lambda m: m.text == "🛠 Админ-панель")
async def btn_admin_panel(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    stats = get_admin_stats()
    text_lines = [
        "🛠 <b>Админ-панель</b>\n",
        f"👤 Пользователей: <b>{stats['users_count']}</b>",
        f"💳 С подпиской: <b>{stats['subs_count']}</b>",
        f"📂 Работ в БД: <b>{stats['works_count']}</b>",
        "",
        "Команды:",
        "/give_sub tg_id plan [days] — выдать/продлить подписку",
    ]
    await message.answer("\n".join(text_lines), parse_mode="HTML")


@dp.message_handler(commands=["give_sub"])
async def admin_give_sub(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split()
    if len(parts) < 3:
        await message.reply(
            "Формат: /give_sub TG_ID PLAN [days]\n"
            "Примеры:\n"
            " /give_sub 123456789 starter 30\n"
            " /give_sub 123456789 creator\n",
        )
        return
    try:
        target_tg_id = int(parts[1])
    except ValueError:
        await message.reply("TG_ID должен быть числом.")
        return
    plan_code = parts[2].lower()
    if plan_code not in PLANS:
        await message.reply("Неизвестный план. Используй: starter / creator / studio.")
        return
    if len(parts) >= 4:
        try:
            days = int(parts[3])
        except ValueError:
            await message.reply("days должен быть числом.")
            return
    else:
        days = SUB_DURATION_DAYS
    new_until = prolong_subscription(target_tg_id, plan_code, days)
    plan = PLANS[plan_code]
    await message.reply(
        f"✅ Пользователю {target_tg_id} выдан тариф {plan['title']} на {days} дней.\n"
        f"Активен до: {new_until.strftime('%d.%m.%Y')}.",
        parse_mode="HTML",
    )
    try:
        await bot.send_message(
            target_tg_id,
            f"🎁 Тебе выдали подписку <b>{plan['title']}</b> на {days} дней!\n"
            f"Активна до: <b>{new_until.strftime('%d.%m.%Y')}</b>.",
            parse_mode="HTML",
        )
    except Exception:
        pass

# -------------------- ОБРАБОТКА ТЕКСТА ПО РЕЖИМАМ --------------------


@dp.message_handler(content_types=types.ContentTypes.TEXT)
async def handle_text(message: types.Message):
    tg_id = message.from_user.id
    txt = message.text.strip()

    # игнорируем команды, которые мы уже обработали
    if txt.startswith("/"):
        return

    mode = user_mode.get(tg_id)
    if not mode:
        await message.answer(
            "Выбери режим с помощью кнопок внизу 👇\n"
            "Например: 🎭 Картинка / Аватар или 🤖 ИИ-ответ.",
        )
        return

    if tg_id in busy_users:
        await message.answer("⏳ Подожди, предыдущий запрос ещё обрабатывается.")
        return

    ok, info = consume_access(tg_id)
    if not ok:
        await message.answer(info, parse_mode="HTML")
        return

    busy_users.add(tg_id)
    try:
        if mode == "image":
            await process_image(message, txt)
        elif mode == "prompt":
            await process_prompt(message, txt)
        elif mode == "chat":
            await process_chat(message, txt)
        elif mode == "translate":
            await process_translate(message, txt)
        elif mode == "product":
            await process_product(message, txt)
        elif mode == "post":
            await process_post(message, txt)
        elif mode == "resume":
            await process_resume(message, txt)
        else:
            await message.answer("Неизвестный режим. Выбери кнопкой снизу.")
    finally:
        if tg_id in busy_users:
            busy_users.remove(tg_id)


async def process_image(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("🎨 Генерирую изображение...")
    image_bytes = generate_image_any(user_text, size="1024x1024")

    bio = io.BytesIO(image_bytes)
    bio.name = "image.png"
    bio.seek(0)

    sent = await message.answer_photo(
        types.InputFile(bio),
        caption="Готово! Вот твоя картинка 🔥",
    )

    # Сохраняем по file_id (не на диск)
    if sent.photo:
        file_id = sent.photo[-1].file_id
    else:
        file_id = None

    save_work(
        tg_id=tg_id,
        mode="image",
        input_text=user_text,
        output_text=None,
        file_id=file_id,
    )


async def process_prompt(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("🧠 Генерирую мощный промт...")
    prompt = generate_prompt(user_text)
    save_work(
        tg_id=tg_id,
        mode="prompt",
        input_text=user_text,
        output_text=prompt,
        file_id=None,
    )
    await message.answer(prompt)


async def process_chat(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("🤖 Думаю над ответом...")
    answer = generate_ai_answer(user_text)
    save_work(
        tg_id=tg_id,
        mode="chat",
        input_text=user_text,
        output_text=answer,
        file_id=None,
    )
    await message.answer(answer)


async def process_translate(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("🌍 Перевожу текст...")
    translated = translate_text(user_text)
    save_work(
        tg_id=tg_id,
        mode="translate",
        input_text=user_text,
        output_text=translated,
        file_id=None,
    )
    await message.answer(translated)


async def process_product(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("📦 Собираю продающее описание...")
    desc = generate_product_description(user_text)
    save_work(
        tg_id=tg_id,
        mode="product",
        input_text=user_text,
        output_text=desc,
        file_id=None,
    )
    await message.answer(desc)


async def process_post(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("📣 Пишу пост для канала...")
    post = generate_channel_post(user_text)
    save_work(
        tg_id=tg_id,
        mode="post",
        input_text=user_text,
        output_text=post,
        file_id=None,
    )
    await message.answer(post)


async def process_resume(message: types.Message, user_text: str):
    tg_id = message.from_user.id
    await message.answer("👤 Оформляю текст...")
    res = generate_resume_or_kp(user_text)
    save_work(
        tg_id=tg_id,
        mode="resume",
        input_text=user_text,
        output_text=res,
        file_id=None,
    )
    await message.answer(res)

# -------------------- KEEPALIVE (REPLIT / ХОСТИНГ) --------------------


async def _health(request):
    return web.Response(text="AI Studio bot is running")


def run_keepalive():
    app = web.Application()
    app.router.add_get("/", _health)
    app.router.add_get("/admin", admin_http_panel)
    port = int(os.getenv("PORT", "8080"))
    web.run_app(app, port=port, handle_signals=False)


if __name__ == "__main__":
    logging.info("Запуск бота AI Studio (CryptoPay, USDT, Replit keepalive)...")
    # мини-вебсервер, чтобы бот не засыпал на Replit / хостинге
    import threading

    threading.Thread(target=run_keepalive, daemon=True).start()
    executor.start_polling(dp, skip_updates=True)
