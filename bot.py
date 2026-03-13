"""Smart Finance Tracker — Telegram-бот на aiogram 3."""

import asyncio
import csv
import io
import logging
import os
import re
import sys
import tempfile
from datetime import datetime
from dotenv import load_dotenv

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import speech_recognition as sr
from pydub import AudioSegment

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    BotCommand,
    BufferedInputFile,
    WebAppInfo,
)

from database import (
    init_db, add_transaction, get_all_transactions, delete_transaction,
    update_transaction, get_transactions_by_period,
    set_budget, get_budgets, delete_budget,
    add_goal, get_goals, add_to_goal, delete_goal,
    add_subscription, get_subscriptions, delete_subscription,
    get_daily_totals,
    create_challenge, get_active_challenges, get_completed_challenges,
    update_challenge_status, add_achievement, get_total_points,
    get_all_user_ids,
)
from parser import parse_expense, parse_multiple_expenses, CATEGORY_KEYWORDS
from ai_parser import is_ai_available, ai_parse_expenses, last_ai_error
from analytics import (
    get_summary_this_month,
    get_summary_last_n_days,
    get_top_expenses,
    get_month_comparison,
)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    sys.exit("Ошибка: задайте BOT_TOKEN в файле .env")

WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))  # Telegram user_id админа для /broadcast


def _webapp_url() -> str:
    """URL Mini App с уникальным параметром для сброса кэша Telegram WebView."""
    if not WEBAPP_URL:
        return ""
    ts = int(datetime.now().timestamp())
    return f"{WEBAPP_URL}?v={ts}"

bot = Bot(token=BOT_TOKEN)
router = Router()

# Хранилище временных данных парсинга (user_id -> parsed result)
pending_expenses: dict[int, dict] = {}

ALL_CATEGORIES = list(CATEGORY_KEYWORDS.keys()) + ["Другое"]


# ─── Команды ────────────────────────────────────────────────


@router.message(CommandStart())
async def cmd_start(message: Message):
    name = message.from_user.first_name or "друг"
    text = (
        f"👋 Привет, <b>{name}</b>!\n\n"
        "Я — <b>Smart Finance Tracker</b>, твой умный помощник "
        "по управлению финансами.\n\n"
        "💡 <b>Что я умею:</b>\n"
        "• Записывать расходы — просто напиши текстом или голосовым\n"
        "• AI сам определит сумму и категорию\n"
        "• Аналитика, бюджеты, цели, подписки, челленджи\n"
        "• Конвертер валют по курсу ЦБ\n\n"
        "✏️ <b>Попробуй прямо сейчас:</b>\n"
        "  <i>Кофе 300</i>\n"
        "  <i>Такси до работы 450</i>\n"
        "  <i>продукты 2500 и обед 600</i>\n\n"
        "📊 Вся аналитика — в <b>Mini App</b> 👇\n"
        "Все команды: /help"
    )
    if WEBAPP_URL:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="📊 Открыть Mini App",
                web_app=WebAppInfo(url=_webapp_url()),
            )],
        ])
        await message.answer(text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await message.answer(text, parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "<b>📱 Основные команды:</b>\n"
        "/analytics — открыть Mini App\n"
        "/income 50000 Зарплата — записать доход\n"
        "/balance — баланс и дневные траты\n"
        "/budget Продукты 15000 — лимит на месяц\n"
        "/budget — показать все бюджеты\n\n"
        "<b>✏️ Управление записями:</b>\n"
        "/edit &lt;ID&gt; сумма 500 — изменить сумму\n"
        "/edit &lt;ID&gt; категория Еда — изменить категорию\n"
        "/delete &lt;ID&gt; — удалить запись\n\n"
        "<b>🛠 Дополнительно:</b>\n"
        "/goal Отпуск 100000 — создать цель\n"
        "/sub Netflix 490 — добавить подписку\n"
        "/convert 100 USD — конвертер валют\n"
        "/export — скачать CSV\n"
        "/split 3000 3 — разделить счёт\n"
        "/news — что нового\n\n"
        "<b>📊 В Mini App:</b>\n"
        "Аналитика · Бюджеты · Цели · Подписки · "
        "Кошельки · Вклады · Челленджи · Покупки · "
        "Долги · Конвертер · Калькулятор чаевых · "
        "Тёмная тема · PIN-защита",
        parse_mode="HTML",
    )


@router.message(Command("analytics"))
async def cmd_analytics(message: Message):
    if not WEBAPP_URL:
        await message.answer(
            "Аналитика ещё не настроена.\n"
            "Установите WEBAPP_URL в переменных окружения."
        )
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="Открыть аналитику",
            web_app=WebAppInfo(url=_webapp_url()),
        )],
    ])
    await message.answer("Нажмите кнопку, чтобы открыть аналитику:", reply_markup=keyboard)


@router.message(Command("dashboard"))
async def cmd_dashboard(message: Message):
    """Обратная совместимость — перенаправляем на /analytics."""
    await cmd_analytics(message)


# ─── Цели ────────────────────────────────────────────────


@router.message(Command("goal"))
async def cmd_goal(message: Message):
    """Создать цель: /goal Отпуск 100000 [2026-06-01]"""
    parts = message.text.split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /goal Название Сумма [Дедлайн]\nПример: /goal Отпуск 100000 2026-06-01")
        return
    name = parts[1]
    try:
        target = float(parts[2])
    except ValueError:
        await message.answer("Сумма должна быть числом.")
        return
    deadline = parts[3] if len(parts) > 3 else None
    try:
        add_goal(message.from_user.id, name, target, deadline)
        msg = f"Цель создана: <b>{name}</b> — {_fmt(target)} руб."
        if deadline:
            msg += f"\nДедлайн: {deadline}"
        await message.answer(msg, parse_mode="HTML")
    except Exception:
        await message.answer(f"Цель «{name}» уже существует. Удалите старую: /goal_del {name}")


@router.message(Command("goals"))
async def cmd_goals(message: Message):
    """Показать все цели."""
    goals = get_goals(message.from_user.id)
    if not goals:
        await message.answer("Нет целей. Создайте: /goal Название Сумма")
        return
    lines = ["<b>Мои цели:</b>\n"]
    for g in goals:
        pct = (g["saved_amount"] / g["target_amount"] * 100) if g["target_amount"] > 0 else 0
        filled = int(pct / 10)
        bar = "█" * filled + "░" * (10 - filled)
        lines.append(
            f"<b>{g['name']}</b>\n"
            f"  [{bar}] {pct:.0f}%\n"
            f"  {_fmt(g['saved_amount'])} / {_fmt(g['target_amount'])} руб."
        )
        if g.get("deadline"):
            lines.append(f"  Дедлайн: {g['deadline']}")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("goal_add"))
async def cmd_goal_add(message: Message):
    """Пополнить цель: /goal_add Отпуск 15000"""
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Формат: /goal_add Название Сумма")
        return
    name = parts[1]
    try:
        amount = float(parts[2])
    except ValueError:
        await message.answer("Сумма должна быть числом.")
        return
    if add_to_goal(message.from_user.id, name, amount):
        await message.answer(f"Цель «{name}» пополнена на {_fmt(amount)} руб.!")
    else:
        await message.answer(f"Цель «{name}» не найдена.")


@router.message(Command("goal_del"))
async def cmd_goal_del(message: Message):
    """Удалить цель: /goal_del Отпуск"""
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /goal_del Название")
        return
    if delete_goal(message.from_user.id, parts[1]):
        await message.answer(f"Цель «{parts[1]}» удалена.")
    else:
        await message.answer(f"Цель «{parts[1]}» не найдена.")


# ─── Подписки ────────────────────────────────────────────


FREQ_ALIASES = {
    "monthly": "monthly", "мес": "monthly", "ежемесячно": "monthly",
    "yearly": "yearly", "год": "yearly", "ежегодно": "yearly",
    "weekly": "weekly", "нед": "weekly", "еженедельно": "weekly",
}
FREQ_LABELS = {"monthly": "мес.", "yearly": "год", "weekly": "нед."}


@router.message(Command("sub"))
async def cmd_sub(message: Message):
    """Добавить подписку: /sub Netflix 490 [monthly]"""
    parts = message.text.split(maxsplit=3)
    if len(parts) < 3:
        await message.answer("Формат: /sub Название Сумма [мес/год/нед]\nПример: /sub Netflix 490")
        return
    name = parts[1]
    try:
        amount = float(parts[2])
    except ValueError:
        await message.answer("Сумма должна быть числом.")
        return
    freq_raw = parts[3].lower() if len(parts) > 3 else "monthly"
    freq = FREQ_ALIASES.get(freq_raw, "monthly")
    add_subscription(message.from_user.id, name, amount, freq)
    await message.answer(
        f"Подписка добавлена: <b>{name}</b> — {_fmt(amount)} руб./{FREQ_LABELS[freq]}",
        parse_mode="HTML",
    )


@router.message(Command("subs"))
async def cmd_subs(message: Message):
    """Показать все подписки."""
    subs = get_subscriptions(message.from_user.id)
    if not subs:
        await message.answer("Нет подписок. Добавьте: /sub Netflix 490")
        return
    total = 0
    lines = ["<b>Мои подписки:</b>\n"]
    for s in subs:
        freq = s["frequency"]
        monthly = s["amount"]
        if freq == "yearly":
            monthly = s["amount"] / 12
        elif freq == "weekly":
            monthly = s["amount"] * 4.33
        total += monthly
        np = s["next_payment"]
        lines.append(f"  <b>{s['name']}</b> — {_fmt(s['amount'])} руб./{FREQ_LABELS.get(freq, freq)}"
                      f"  (след: {np})")
    lines.append(f"\n<b>Итого в месяц: {_fmt(total)} руб.</b>")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("sub_del"))
async def cmd_sub_del(message: Message):
    """Удалить подписку: /sub_del Netflix"""
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /sub_del Название")
        return
    if delete_subscription(message.from_user.id, parts[1]):
        await message.answer(f"Подписка «{parts[1]}» удалена.")
    else:
        await message.answer(f"Подписка «{parts[1]}» не найдена.")


# ─── Календарь ────────────────────────────────────────────


@router.message(Command("calendar"))
async def cmd_calendar(message: Message):
    """Эмодзи-календарь расходов за месяц."""
    import calendar as cal_mod
    user_id = message.from_user.id
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    txns = get_transactions_by_period(start, end, user_id)

    daily = {}
    for t in txns:
        if t["amount"] > 0:
            day = int(str(t["created_at"])[8:10])
            daily[day] = daily.get(day, 0) + t["amount"]

    if not daily:
        await message.answer("Нет данных за этот месяц.")
        return

    max_val = max(daily.values())
    month_cal = cal_mod.monthcalendar(now.year, now.month)
    months_ru = ["", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
                 "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
    lines = [f"<b>Календарь — {months_ru[now.month]} {now.year}</b>\n"]
    lines.append("<code>Пн Вт Ср Чт Пт Сб Вс</code>")
    for week in month_cal:
        row = ""
        for day in week:
            if day == 0:
                row += "  "
            else:
                total = daily.get(day, 0)
                if total == 0:
                    row += "⬜"
                elif total < max_val * 0.25:
                    row += "🟩"
                elif total < max_val * 0.5:
                    row += "🟨"
                elif total < max_val * 0.75:
                    row += "🟧"
                else:
                    row += "🟥"
        lines.append(row)

    lines.append(f"\nМакс: {_fmt(max_val)} руб./день")
    lines.append("🟩 мало → 🟥 много")
    await message.answer("\n".join(lines), parse_mode="HTML")


# ─── Челленджи ────────────────────────────────────────────

pending_challenges: dict[int, dict] = {}


@router.message(Command("challenge"))
async def cmd_challenge(message: Message):
    """Создать челлендж."""
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Лимит на день (7 дней)", callback_data="ch_type:daily_limit")],
        [InlineKeyboardButton(text="Без категории (7 дней)", callback_data="ch_type:no_category")],
        [InlineKeyboardButton(text="Лимит на период (7 дней)", callback_data="ch_type:total_limit")],
    ])
    await message.answer("Выберите тип челленджа:", reply_markup=keyboard)


@router.callback_query(F.data.startswith("ch_type:"))
async def cb_challenge_type(callback: CallbackQuery):
    ch_type = callback.data.split(":")[1]
    uid = callback.from_user.id
    pending_challenges[uid] = {"type": ch_type}

    if ch_type == "daily_limit":
        await callback.message.answer("Введите лимит в руб./день (например: 500):")
    elif ch_type == "no_category":
        await callback.message.answer("Введите категорию, от которой отказываетесь (например: Еда и напитки):")
    elif ch_type == "total_limit":
        await callback.message.answer("Введите лимит на 7 дней в руб. (например: 5000):")
    await callback.answer()


@router.message(Command("challenges"))
async def cmd_challenges(message: Message):
    """Показать активные челленджи."""
    uid = message.from_user.id
    active = get_active_challenges(uid)
    completed = get_completed_challenges(uid)
    points = get_total_points(uid)

    lines = [f"<b>Очки: {points}</b>\n"]

    if active:
        lines.append("<b>Активные:</b>")
        for ch in active:
            started = ch["started_at"]
            if isinstance(started, str):
                try:
                    started = datetime.fromisoformat(started)
                except (ValueError, TypeError):
                    started = datetime.now()
            from datetime import timedelta
            end_date = started + timedelta(days=ch["duration_days"])
            days_left = max(0, (end_date - datetime.now()).days)

            type_label = {"daily_limit": "Лимит/день", "no_category": "Без категории", "total_limit": "Лимит/период"}.get(ch["type"], ch["type"])
            cat = f" ({ch['category']})" if ch.get("category") else ""
            lines.append(f"  {type_label}{cat}: {_fmt(ch['target_value'])} руб. — {days_left} дн. осталось")
    else:
        lines.append("Нет активных челленджей.")

    if completed:
        lines.append(f"\n<b>Выполнено: {len(completed)}</b>")

    await message.answer("\n".join(lines), parse_mode="HTML")


# ─── Конвертер валют ─────────────────────────────────────

_cbr_cache = {"rates": {}, "updated_at": None}
CBR_URL = "https://www.cbr-xml-daily.ru/daily_json.js"


async def _fetch_cbr_rates() -> dict:
    """Курсы ЦБ с кешем на 1 час."""
    import aiohttp as _aiohttp
    from datetime import timedelta
    now = datetime.now()
    if _cbr_cache["updated_at"] and (now - _cbr_cache["updated_at"]) < timedelta(hours=1):
        return _cbr_cache["rates"]
    try:
        async with _aiohttp.ClientSession() as session:
            async with session.get(CBR_URL, timeout=_aiohttp.ClientTimeout(total=5)) as resp:
                data = await resp.json(content_type=None)
        rates = {}
        for code, info in data.get("Valute", {}).items():
            rates[code] = {
                "name": info["Name"],
                "value": info["Value"],
                "nominal": info["Nominal"],
                "rate": info["Value"] / info["Nominal"],
            }
        _cbr_cache["rates"] = rates
        _cbr_cache["updated_at"] = now
        return rates
    except Exception:
        return _cbr_cache["rates"]


@router.message(Command("convert"))
async def cmd_convert(message: Message):
    """/convert 100 USD"""
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Формат: /convert 100 USD")
        return
    try:
        amount = float(parts[1])
    except ValueError:
        await message.answer("Первый аргумент — число.")
        return
    currency = parts[2].upper()
    rates = await _fetch_cbr_rates()
    if not rates:
        await message.answer("Не удалось получить курсы ЦБ. Попробуйте позже.")
        return
    if currency not in rates:
        await message.answer(f"Валюта «{currency}» не найдена. Примеры: USD, EUR, CNY, GBP")
        return
    r = rates[currency]
    rub = amount * r["rate"]
    lines = [
        f"<b>{amount:.2f} {currency} = {_fmt(rub)} руб.</b>",
        f"Курс: 1 {currency} = {r['rate']:.4f} руб.",
        f"({r['name']})",
        "",
        "<b>Популярные:</b>",
    ]
    for code in ["USD", "EUR", "CNY", "GBP"]:
        if code in rates:
            lines.append(f"  {code}: {rates[code]['rate']:.2f} руб.")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("history"))
async def cmd_history(message: Message):
    user_id = message.from_user.id
    transactions = get_all_transactions(user_id)
    if not transactions:
        await message.answer("Нет записей.")
        return

    last_10 = transactions[:10]
    total = sum(t["amount"] for t in transactions)

    lines = ["<b>Последние операции:</b>\n"]
    for t in last_10:
        date_str = str(t["created_at"])[:10]
        lines.append(
            f"<code>#{t['id']}</code> {date_str} | "
            f"{t['amount']:.0f} руб. | {t['category']}\n"
            f"  <i>{t['raw_description'][:50]}</i>"
        )

    lines.append(f"\nВсего записей: {len(transactions)}")
    lines.append(f"Общая сумма: <b>{_fmt(total)} руб.</b>")

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("month"))
async def cmd_month(message: Message):
    user_id = message.from_user.id
    summary = get_summary_this_month(user_id)
    await message.answer(_format_summary("Аналитика за месяц", summary), parse_mode="HTML")


@router.message(Command("week"))
async def cmd_week(message: Message):
    user_id = message.from_user.id
    summary = get_summary_last_n_days(7, user_id)
    await message.answer(_format_summary("Аналитика за неделю", summary), parse_mode="HTML")


@router.message(Command("top"))
async def cmd_top(message: Message):
    user_id = message.from_user.id
    top = get_top_expenses(10, user_id)
    if not top:
        await message.answer("Нет записей.")
        return

    lines = ["<b>Топ крупных трат:</b>\n"]
    for i, t in enumerate(top, 1):
        date_str = str(t["created_at"])[:10]
        lines.append(f"{i}. {t['amount']:.0f} руб. — {t['category']} ({date_str})\n   <i>{t['raw_description'][:50]}</i>")

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("categories"))
async def cmd_categories(message: Message):
    lines = ["<b>Категории расходов:</b>\n"]
    for i, cat in enumerate(ALL_CATEGORIES, 1):
        lines.append(f"  {i}. {cat}")
    await message.answer("\n".join(lines), parse_mode="HTML")


# ─── Редактирование записей (/edit) ──────────────────────────


@router.message(Command("edit"))
async def cmd_edit(message: Message):
    """Редактировать запись: /edit 5 сумма 500 или /edit 5 категория Еда"""
    user_id = message.from_user.id
    parts = message.text.split(maxsplit=3)

    if len(parts) < 4:
        await message.answer(
            "Формат:\n"
            "/edit &lt;ID&gt; сумма 500\n"
            "/edit &lt;ID&gt; категория Продукты",
            parse_mode="HTML",
        )
        return

    try:
        tx_id = int(parts[1])
    except ValueError:
        await message.answer("ID должен быть числом.")
        return

    field = parts[2].lower()
    value = parts[3].strip()

    if field in ("сумма", "amount"):
        try:
            amount = float(value.replace(",", ".").replace(" ", ""))
            if update_transaction(tx_id, user_id, amount=amount):
                await message.answer(f"Запись #{tx_id}: сумма изменена на {_fmt(amount)} руб.")
            else:
                await message.answer(f"Запись #{tx_id} не найдена.")
        except ValueError:
            await message.answer("Некорректная сумма.")
    elif field in ("категория", "category", "кат"):
        # Ищем категорию по началу слова
        matched = None
        for cat in ALL_CATEGORIES:
            if cat.lower().startswith(value.lower()):
                matched = cat
                break
        if not matched:
            await message.answer(f"Категория «{value}» не найдена. /categories")
            return
        if update_transaction(tx_id, user_id, category=matched):
            await message.answer(f"Запись #{tx_id}: категория изменена на {matched}.")
        else:
            await message.answer(f"Запись #{tx_id} не найдена.")
    else:
        await message.answer("Можно менять: сумма, категория")


# ─── Бюджет (/budget) ────────────────────────────────────────


@router.message(Command("budget"))
async def cmd_budget(message: Message):
    """Установить или показать бюджет: /budget Продукты 15000"""
    user_id = message.from_user.id
    parts = message.text.split(maxsplit=2)

    if len(parts) == 1:
        # Показать все бюджеты
        budgets = get_budgets(user_id)
        if not budgets:
            await message.answer("Бюджеты не установлены.\nУстановить: /budget Продукты 15000")
            return

        # Получаем траты за текущий месяц
        now = datetime.now()
        start = now.replace(day=1).strftime("%Y-%m-%d")
        end = now.strftime("%Y-%m-%d")
        txns = get_transactions_by_period(start, end, user_id)
        spent_by_cat = {}
        for t in txns:
            spent_by_cat[t["category"]] = spent_by_cat.get(t["category"], 0) + t["amount"]

        lines = ["<b>Бюджеты на месяц:</b>\n"]
        for b in budgets:
            cat = b["category"]
            limit = b["monthly_limit"]
            spent = spent_by_cat.get(cat, 0)
            pct = (spent / limit * 100) if limit > 0 else 0
            bar_len = min(10, int(pct / 10))
            bar = "█" * bar_len + "░" * (10 - bar_len)
            status = "!!!" if pct >= 90 else ""
            lines.append(f"{bar} {cat}: {_fmt(spent)}/{_fmt(limit)} руб. ({pct:.0f}%) {status}")

        await message.answer("\n".join(lines), parse_mode="HTML")
        return

    if len(parts) < 3:
        await message.answer("Формат: /budget Продукты 15000")
        return

    category = parts[1]
    # Ищем категорию
    matched = None
    for cat in ALL_CATEGORIES:
        if cat.lower().startswith(category.lower()):
            matched = cat
            break
    if not matched:
        await message.answer(f"Категория «{category}» не найдена. /categories")
        return

    try:
        limit = float(parts[2].replace(",", ".").replace(" ", ""))
    except ValueError:
        await message.answer("Лимит должен быть числом.")
        return

    set_budget(user_id, matched, limit)
    await message.answer(f"Бюджет установлен: {matched} — {_fmt(limit)} руб./мес.")


@router.message(Command("budget_del"))
async def cmd_budget_del(message: Message):
    """Удалить бюджет: /budget_del Продукты"""
    user_id = message.from_user.id
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /budget_del Продукты")
        return

    category = parts[1].strip()
    matched = None
    for cat in ALL_CATEGORIES:
        if cat.lower().startswith(category.lower()):
            matched = cat
            break
    if not matched:
        await message.answer(f"Категория «{category}» не найдена.")
        return

    if delete_budget(user_id, matched):
        await message.answer(f"Бюджет для «{matched}» удалён.")
    else:
        await message.answer(f"Бюджет для «{matched}» не был установлен.")


# ─── Сравнение месяцев (/compare) ────────────────────────────


@router.message(Command("compare"))
async def cmd_compare(message: Message):
    user_id = message.from_user.id
    cmp = get_month_comparison(user_id)

    if cmp["current_count"] == 0 and cmp["previous_count"] == 0:
        await message.answer("Нет данных для сравнения.")
        return

    arrow = "↑" if cmp["diff"] > 0 else ("↓" if cmp["diff"] < 0 else "=")
    sign = "+" if cmp["diff"] > 0 else ""

    lines = [
        "<b>Сравнение с прошлым месяцем:</b>\n",
        f"Этот месяц: <b>{_fmt(cmp['current_total'])} руб.</b> ({cmp['current_count']} операций)",
        f"Прошлый:    <b>{_fmt(cmp['previous_total'])} руб.</b> ({cmp['previous_count']} операций)",
        f"Разница: {arrow} {sign}{_fmt(cmp['diff'])} руб. ({sign}{cmp['diff_pct']:.0f}%)\n",
    ]

    if cmp["by_category"]:
        lines.append("<b>По категориям:</b>")
        for c in cmp["by_category"]:
            sign_c = "+" if c["diff"] > 0 else ""
            lines.append(f"  {c['category']}: {_fmt(c['current'])} vs {_fmt(c['previous'])} ({sign_c}{_fmt(c['diff'])})")

    await message.answer("\n".join(lines), parse_mode="HTML")


# ─── График (/chart) ─────────────────────────────────────────


@router.message(Command("chart"))
async def cmd_chart(message: Message):
    user_id = message.from_user.id
    summary = get_summary_this_month(user_id)

    if not summary["by_category"]:
        await message.answer("Нет данных за этот месяц.")
        return

    # Только расходы (без доходов)
    expense_cats = [c for c in summary["by_category"] if c["category"] != "Доход"]
    if not expense_cats:
        await message.answer("Нет расходов за этот месяц.")
        return

    cats = [c["category"] for c in expense_cats]
    totals = [c["total"] for c in expense_cats]
    expenses_total = sum(totals)

    fig, ax = plt.subplots(figsize=(8, 5))
    colors = plt.cm.Set3.colors[:len(cats)]
    ax.barh(cats, totals, color=colors)
    ax.set_xlabel("Руб.")
    ax.set_title(f"Расходы за {summary['period']}")
    for i, v in enumerate(totals):
        ax.text(v + max(totals) * 0.01, i, f"{v:,.0f}".replace(",", " "), va="center", fontsize=9)
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100)
    plt.close(fig)
    buf.seek(0)

    # Считаем доходы за месяц
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    month_txns = get_transactions_by_period(start, end, user_id)
    income = sum(abs(t["amount"]) for t in month_txns if t["amount"] < 0)
    balance = income - expenses_total

    caption = f"Расходы: {_fmt(expenses_total)} руб."
    if income > 0:
        caption += f"\nДоходы: +{_fmt(income)} руб."
        caption += f"\nИтого: {_fmt(balance)} руб."

    photo = BufferedInputFile(buf.read(), filename="chart.png")
    await message.answer_photo(photo, caption=caption)


# ─── Экспорт CSV (/export) ───────────────────────────────────


@router.message(Command("export"))
async def cmd_export(message: Message):
    user_id = message.from_user.id
    transactions = get_all_transactions(user_id)
    if not transactions:
        await message.answer("Нет записей для экспорта.")
        return

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Дата", "Описание", "Сумма", "Категория"])
    for t in transactions:
        writer.writerow([t["id"], str(t["created_at"])[:19], t["raw_description"], t["amount"], t["category"]])

    data = output.getvalue().encode("utf-8-sig")  # BOM для Excel
    doc = BufferedInputFile(data, filename="expenses.csv")
    await message.answer_document(doc, caption=f"Экспорт: {len(transactions)} записей")


# ─── Доходы (/income, /balance) ──────────────────────────────


@router.message(Command("income"))
async def cmd_income(message: Message):
    """Записать доход: /income 50000 Зарплата"""
    user_id = message.from_user.id
    parts = message.text.split(maxsplit=2)

    if len(parts) < 2:
        await message.answer("Формат: /income 50000 Зарплата")
        return

    try:
        amount = float(parts[1].replace(",", ".").replace(" ", ""))
    except ValueError:
        await message.answer("Сумма должна быть числом.")
        return

    desc = parts[2] if len(parts) > 2 else "Доход"

    tx_id = add_transaction(
        raw_description=desc,
        amount=-amount,  # Доходы — отрицательные суммы (чтобы отличать от расходов)
        category="Доход",
        user_id=user_id,
    )
    await message.answer(f"Доход записан: +{_fmt(amount)} руб. — {desc} (#{tx_id})")


@router.message(Command("balance"))
async def cmd_balance(message: Message):
    user_id = message.from_user.id
    transactions = get_all_transactions(user_id)
    if not transactions:
        await message.answer("Нет записей.")
        return

    income = sum(abs(t["amount"]) for t in transactions if t["amount"] < 0)
    expenses = sum(t["amount"] for t in transactions if t["amount"] > 0)
    balance = income - expenses

    # За текущий месяц
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    month_txns = get_transactions_by_period(start, end, user_id)
    month_income = sum(abs(t["amount"]) for t in month_txns if t["amount"] < 0)
    month_expenses = sum(t["amount"] for t in month_txns if t["amount"] > 0)
    month_balance = month_income - month_expenses

    # Сегодня
    today = now.strftime("%Y-%m-%d")
    today_txns = get_transactions_by_period(today, today, user_id)
    today_spent = sum(t["amount"] for t in today_txns if t["amount"] > 0)

    lines = [
        "<b>Баланс:</b>\n",
        f"Сегодня: <b>-{_fmt(today_spent)} руб.</b>\n",
        f"<b>За текущий месяц:</b>",
        f"  Доходы: +{_fmt(month_income)} руб.",
        f"  Расходы: -{_fmt(month_expenses)} руб.",
        f"  Баланс: <b>{_fmt(month_balance)} руб.</b>\n",
        f"<b>За всё время:</b>",
        f"  Баланс: <b>{_fmt(balance)} руб.</b>",
    ]
    if WEBAPP_URL:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📊 Открыть Mini App", web_app=WebAppInfo(url=_webapp_url()))],
        ])
        await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)
    else:
        await message.answer("\n".join(lines), parse_mode="HTML")


# ─── AI диагностика (/ai_status) ─────────────────────────────


@router.message(Command("ai_status"))
async def cmd_ai_status(message: Message):
    from ai_parser import last_ai_error, GROQ_API_KEY, TEXT_MODEL
    if is_ai_available():
        key_preview = GROQ_API_KEY[:8] + "..." + GROQ_API_KEY[-4:] if len(GROQ_API_KEY) > 12 else "короткий"
        status = f"AI доступен\nКлюч: {key_preview}\nМодель: {TEXT_MODEL}"
        test = ai_parse_expenses("кофе 300")
        if test:
            status += f"\nТест: OK"
        else:
            from ai_parser import last_ai_error as err
            status += f"\nТест: ОШИБКА\n{err or 'неизвестная'}"
    else:
        status = "AI НЕДОСТУПЕН\nПричина: GROQ_API_KEY не задан или groq не установлен"

    await message.answer(f"<b>Статус AI:</b>\n<code>{status}</code>", parse_mode="HTML")


# ─── Удаление (/delete) ──────────────────────────────────────


@router.message(Command("delete"))
async def cmd_delete(message: Message):
    user_id = message.from_user.id
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Укажите ID записи: /delete 5")
        return

    try:
        tx_id = int(parts[1])
    except ValueError:
        await message.answer("ID должен быть числом.")
        return

    if delete_transaction(tx_id, user_id):
        await message.answer(f"Запись #{tx_id} удалена.")
    else:
        await message.answer(f"Запись #{tx_id} не найдена.")


# ─── Обработка голосовых сообщений ─────────────────────────────


async def _transcribe_voice(message: Message) -> str | None:
    """Скачать голосовое, конвертировать OGG->WAV, распознать текст."""
    voice = message.voice
    file = await bot.get_file(voice.file_id)
    file_bytes = await bot.download_file(file.file_path)

    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as ogg_file:
        ogg_file.write(file_bytes.read())
        ogg_path = ogg_file.name

    try:
        audio = AudioSegment.from_file(ogg_path, format="ogg")
        wav_path = ogg_path.replace(".ogg", ".wav")
        audio.export(wav_path, format="wav")

        recognizer = sr.Recognizer()
        with sr.AudioFile(wav_path) as source:
            audio_data = recognizer.record(source)

        text = recognizer.recognize_google(audio_data, language="ru-RU")
        return text
    except sr.UnknownValueError:
        logging.warning("Голосовое: речь не распознана")
        return None
    except sr.RequestError as e:
        logging.error(f"Голосовое: ошибка Google API: {e}")
        return None
    finally:
        for p in [ogg_path, ogg_path.replace(".ogg", ".wav")]:
            try:
                os.unlink(p)
            except OSError:
                pass


@router.message(F.voice)
async def handle_voice(message: Message):
    await message.answer("Распознаю голосовое сообщение...")

    try:
        text = await _transcribe_voice(message)
    except Exception as e:
        logging.error(f"Ошибка при обработке голосового: {e}", exc_info=True)
        await message.answer(f"Ошибка обработки голосового: {type(e).__name__}: {e}")
        return

    if text is None:
        await message.answer("Не удалось распознать речь. Попробуйте ещё раз или напишите текстом.")
        return

    intent = _detect_query_intent(text)
    if intent:
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await _handle_intent(intent, message)
        return

    await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")

    # AI-парсинг
    if is_ai_available():
        items = ai_parse_expenses(text)
        if items:
            await _save_multiple_expenses(message, items)
            return

    # Fallback: локальный парсер
    items = parse_multiple_expenses(text)
    if items:
        await _save_multiple_expenses(message, items)
        return

    await message.answer("Не удалось определить сумму. Попробуй указать её явно.")


# ─── Распознавание текстовых запросов ─────────────────────────

_QUERY_PATTERNS: list[tuple[str, str]] = [
    (r"(?:аналитик|стат[иі]стик|трат|расход|отчёт|отчет).*(?:недел|7\s*дн)", "week"),
    (r"(?:за\s+недел|за\s+7\s*дн)", "week"),
    (r"(?:недел).*(?:аналитик|стат|трат|расход|отчёт|отчет)", "week"),
    (r"(?:аналитик|стат[иі]стик|трат|расход|отчёт|отчет).*(?:месяц|30\s*дн)", "month"),
    (r"(?:за\s+месяц|за\s+30\s*дн)", "month"),
    (r"(?:месяц).*(?:аналитик|стат|трат|расход|отчёт|отчет)", "month"),
    (r"(?:истори|послед|покажи.*(?:запис|операц|трат))", "history"),
    (r"(?:мои\s+(?:трат|расход|операц|запис))", "history"),
    (r"(?:все\s+(?:трат|расход|операц|запис))", "history"),
    (r"(?:топ|крупн|больш).*(?:трат|расход|покуп)", "top"),
    (r"(?:самые\s+(?:дорог|крупн|больш))", "top"),
    (r"(?:категори|список\s+категори|какие\s+категори)", "categories"),
    (r"(?:помо[гщ]|что\s+(?:ты\s+)?умеешь|как\s+пользовать|команд)", "help"),
    (r"(?:сравн|сравни|прошл.*месяц)", "compare"),
    (r"(?:график|диаграмм|chart)", "chart"),
    (r"(?:баланс|сальдо|итого)", "balance"),
    (r"(?:бюджет|лимит)", "budget"),
    (r"(?:экспорт|скачать|csv)", "export"),
]


def _detect_query_intent(text: str) -> str | None:
    lower = text.lower().strip()
    for pattern, intent in _QUERY_PATTERNS:
        if re.search(pattern, lower):
            return intent
    return None


async def _handle_intent(intent: str, message: Message):
    """Выполнить распознанный intent."""
    handlers = {
        "week": cmd_week,
        "month": cmd_month,
        "history": cmd_history,
        "top": cmd_top,
        "categories": cmd_categories,
        "help": cmd_help,
        "compare": cmd_compare,
        "chart": cmd_chart,
        "balance": cmd_balance,
        "budget": cmd_budget,
        "export": cmd_export,
    }
    handler = handlers.get(intent)
    if handler:
        await handler(message)


# ─── Сохранение нескольких трат ────────────────────────────────


async def _check_budget_warning(user_id: int, category: str) -> str | None:
    """Проверить, не превышен ли бюджет после добавления траты."""
    budgets = get_budgets(user_id)
    budget_map = {b["category"]: b["monthly_limit"] for b in budgets}
    if category not in budget_map:
        return None

    limit = budget_map[category]
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    txns = get_transactions_by_period(start, end, user_id)
    spent = sum(t["amount"] for t in txns if t["category"] == category and t["amount"] > 0)

    pct = (spent / limit * 100) if limit > 0 else 0
    if pct >= 100:
        return f"Бюджет {category} ПРЕВЫШЕН: {_fmt(spent)}/{_fmt(limit)} руб. ({pct:.0f}%)"
    elif pct >= 80:
        return f"Внимание: {category} — {_fmt(spent)}/{_fmt(limit)} руб. ({pct:.0f}%)"
    return None


async def _save_multiple_expenses(message: Message, items: list[dict]):
    user_id = message.from_user.id

    if len(items) == 1:
        pending_expenses[user_id] = items[0]
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="Сохранить", callback_data="save"),
                InlineKeyboardButton(text="Изменить категорию", callback_data="change_cat"),
            ],
            [InlineKeyboardButton(text="Отмена", callback_data="cancel")],
        ])
        r = items[0]
        await message.answer(
            f"<b>Распознано:</b>\n"
            f"Сумма: <b>{r['amount']:.0f} руб.</b>\n"
            f"Категория: <b>{r['category']}</b>\n\n"
            f"Сохранить?",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
        return

    pending_expenses[user_id] = items
    lines = ["<b>Распознано несколько трат:</b>\n"]
    total = 0
    for i, r in enumerate(items, 1):
        lines.append(f"{i}. {r['raw_description'][:40]} — <b>{r['amount']:.0f} руб.</b> [{r['category']}]")
        total += r["amount"]
    lines.append(f"\n<b>Итого: {_fmt(total)} руб.</b>")
    lines.append(f"\nСохранить все {len(items)} записей?")

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"Сохранить все ({len(items)})", callback_data="save_all"),
            InlineKeyboardButton(text="Отмена", callback_data="cancel"),
        ],
    ])
    await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=keyboard)


# ─── Broadcast (рассылка обновлений) ──────────────────────


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    """Рассылка обновления всем пользователям.

    Только для админа (ADMIN_ID в .env).
    Использование: /broadcast Текст сообщения
    Можно ответить на фото (reply) — тогда фото + текст отправится всем.
    """
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        await message.answer("⛔ Эта команда доступна только администратору.")
        return

    text = message.text.replace("/broadcast", "", 1).strip() if message.text else ""

    # Если ответ на фото — отправим фото + подпись
    photo = None
    if message.reply_to_message and message.reply_to_message.photo:
        photo = message.reply_to_message.photo[-1].file_id
        if not text:
            text = message.reply_to_message.caption or ""

    if not text and not photo:
        await message.answer(
            "Формат: /broadcast Текст обновления\n\n"
            "Или ответьте (reply) на картинку и напишите /broadcast Описание — "
            "тогда всем придёт картинка с текстом.\n\n"
            "Пример:\n<code>/broadcast 🚀 Обновление v2.5!\n"
            "• Портфель вкладов\n"
            "• Пагинация операций\n"
            "• Новый дизайн навигации</code>",
            parse_mode="HTML",
        )
        return

    user_ids = get_all_user_ids()
    if not user_ids:
        await message.answer("Нет пользователей для рассылки.")
        return

    sent, failed = 0, 0
    header = "📢 <b>Обновление Smart Finance Tracker</b>\n\n"
    full_text = header + text

    for uid in user_ids:
        try:
            if photo:
                await bot.send_photo(uid, photo, caption=full_text, parse_mode="HTML")
            else:
                await bot.send_message(uid, full_text, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)  # Rate limiting

    await message.answer(
        f"✅ Рассылка завершена!\n"
        f"Доставлено: {sent}\n"
        f"Не доставлено: {failed}\n"
        f"Всего пользователей: {len(user_ids)}"
    )


# ─── Новости / Changelog ──────────────────────────────────


APP_NEWS = [
    {
        "version": "3.0",
        "date": "2026-03-11",
        "items": [
            "📝 Запись расходов и доходов прямо в Mini App",
            "✏️ Редактирование и удаление операций в Mini App",
            "📅 Фильтр операций по дате",
            "🏦 Портфель вкладов сохраняется на сервере",
            "📋 Заметки к операциям",
            "✅ Улучшенные формы с валидацией",
            "📂 Категории загружаются с сервера",
        ],
    },
    {
        "version": "2.5",
        "date": "2026-03-09",
        "items": [
            "📊 Тренды и прогнозы расходов",
            "💡 AI-рекомендации по экономии",
            "🔔 Уведомления о подписках и бюджетах",
            "🏦 Калькулятор вкладов",
            "📄 Пагинация операций (15 на страницу)",
            "📢 Рассылка обновлений (broadcast)",
        ],
    },
    {
        "version": "2.0",
        "date": "2026-03-06",
        "items": [
            "🌐 Mini App — аналитика в браузере",
            "🎯 Цели накопления",
            "💳 Управление подписками",
            "📊 Бюджеты по категориям",
            "🏆 Челленджи и достижения",
        ],
    },
]


@router.message(Command("news"))
async def cmd_news(message: Message):
    """Показать последние обновления приложения."""
    lines = ["📰 <b>Что нового в Smart Finance Tracker</b>\n"]
    for release in APP_NEWS:
        lines.append(f"<b>v{release['version']}</b>  ({release['date']})")
        for item in release["items"]:
            lines.append(f"  • {item}")
        lines.append("")
    lines.append("Следите за обновлениями! 🚀")
    await message.answer("\n".join(lines), parse_mode="HTML")


# ─── Разделение счёта ─────────────────────────────────────────


@router.message(Command("split"))
async def cmd_split(message: Message):
    """Разделить счёт: /split <сумма> <кол-во людей> [описание]."""
    args = (message.text or "").split(maxsplit=3)
    if len(args) < 3:
        await message.answer(
            "📐 <b>Разделить счёт</b>\n\n"
            "Формат: /split &lt;сумма&gt; &lt;кол-во&gt; [описание]\n\n"
            "Примеры:\n"
            "<code>/split 3000 3</code> — 3000 руб. на троих\n"
            "<code>/split 5000 4 Ужин</code> — 5000 руб. на четверых",
            parse_mode="HTML",
        )
        return

    try:
        total = float(args[1].replace(",", "."))
        people = int(args[2])
    except (ValueError, IndexError):
        await message.answer("❌ Неверный формат. Пример: /split 3000 3")
        return

    if people < 2:
        await message.answer("❌ Нужно минимум 2 человека")
        return
    if total <= 0:
        await message.answer("❌ Сумма должна быть больше 0")
        return

    per_person = total / people
    desc = args[3] if len(args) > 3 else "Общий счёт"

    # Красивый вывод
    lines = [
        f"📐 <b>Разделение счёта</b>",
        f"",
        f"💰 Итого: <b>{total:,.0f}</b> руб.",
        f"👥 Участников: <b>{people}</b>",
        f"📝 {desc}",
        f"",
        f"━━━━━━━━━━━━━━━",
        f"💸 Каждый платит: <b>{per_person:,.2f} руб.</b>",
    ]

    # Если не делится ровно — показать остаток
    remainder = total - (per_person * people)
    if abs(remainder) > 0.01:
        rounded_per = round(per_person)
        actual_total = rounded_per * people
        diff = total - actual_total
        lines.append(f"")
        lines.append(f"💡 При округлении ({rounded_per:,.0f} × {people}): разница {diff:+,.2f} руб.")

    await message.answer("\n".join(lines), parse_mode="HTML")


# ─── Обработка текстовых сообщений (парсинг трат) ───────────


@router.message(F.text)
async def handle_expense_text(message: Message):
    user_id = message.from_user.id
    text = message.text.strip()

    # Обработка создания челленджа
    if user_id in pending_challenges:
        ch = pending_challenges.pop(user_id)
        ch_type = ch["type"]
        if ch_type == "no_category":
            cat = text.strip()
            cid = create_challenge(user_id, ch_type, 0, category=cat, duration_days=7)
            await message.answer(f"Челлендж создан: без «{cat}» 7 дней! (#{cid})")
        else:
            try:
                target = float(text.strip())
            except ValueError:
                await message.answer("Введите число.")
                return
            cid = create_challenge(user_id, ch_type, target, duration_days=7)
            label = "руб./день" if ch_type == "daily_limit" else "руб. за 7 дней"
            await message.answer(f"Челлендж создан: {_fmt(target)} {label}! (#{cid})")
        return

    intent = _detect_query_intent(text)
    if intent:
        await _handle_intent(intent, message)
        return

    # AI-парсинг
    if is_ai_available():
        items = ai_parse_expenses(text)
        if items:
            await _save_multiple_expenses(message, items)
            return
        from ai_parser import last_ai_error
        if last_ai_error:
            logging.warning(f"AI ошибка: {last_ai_error} | текст: {text[:80]}")

    # Fallback: локальный парсер
    items = parse_multiple_expenses(text)
    if items:
        await _save_multiple_expenses(message, items)
        return

    await message.answer(
        "Не удалось определить сумму. Попробуй указать её явно, например:\n"
        "<i>Кофе 300</i>",
        parse_mode="HTML",
    )


# ─── Callback-обработчики (inline-кнопки) ───────────────────


@router.callback_query(F.data == "save")
async def cb_save(callback: CallbackQuery):
    user_id = callback.from_user.id
    data = pending_expenses.pop(user_id, None)
    if data is None:
        await callback.answer("Данные устарели, введите трату заново.")
        return

    if isinstance(data, list):
        data = data[0]

    tx_id = add_transaction(
        raw_description=data["raw_description"],
        amount=data["amount"],
        category=data["category"],
        user_id=user_id,
    )

    text = (
        f"<b>Сохранено!</b> (ID: {tx_id})\n"
        f"{data['amount']:.0f} руб. — {data['category']}\n"
        f"<i>{data['raw_description']}</i>"
    )

    # Проверка бюджета
    warning = await _check_budget_warning(user_id, data["category"])
    if warning:
        text += f"\n\n⚠️ {warning}"

    await callback.message.edit_text(text, parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "save_all")
async def cb_save_all(callback: CallbackQuery):
    user_id = callback.from_user.id
    data = pending_expenses.pop(user_id, None)
    if data is None:
        await callback.answer("Данные устарели, введите трату заново.")
        return

    if not isinstance(data, list):
        data = [data]

    lines = [f"<b>Сохранено {len(data)} записей:</b>\n"]
    total = 0
    warnings = set()
    for item in data:
        tx_id = add_transaction(
            raw_description=item["raw_description"],
            amount=item["amount"],
            category=item["category"],
            user_id=user_id,
        )
        lines.append(f"#{tx_id} {item['raw_description'][:40]} — {item['amount']:.0f} руб. [{item['category']}]")
        total += item["amount"]

        w = await _check_budget_warning(user_id, item["category"])
        if w:
            warnings.add(w)

    lines.append(f"\n<b>Итого: {_fmt(total)} руб.</b>")
    for w in warnings:
        lines.append(f"\n⚠️ {w}")

    await callback.message.edit_text("\n".join(lines), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery):
    user_id = callback.from_user.id
    pending_expenses.pop(user_id, None)
    await callback.message.edit_text("Отменено.")
    await callback.answer()


@router.callback_query(F.data == "change_cat")
async def cb_change_category(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id not in pending_expenses:
        await callback.answer("Данные устарели, введите трату заново.")
        return

    buttons = []
    row = []
    for cat in ALL_CATEGORIES:
        row.append(InlineKeyboardButton(text=cat, callback_data=f"cat:{cat}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])

    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.message.edit_text("Выберите категорию:", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("cat:"))
async def cb_select_category(callback: CallbackQuery):
    user_id = callback.from_user.id
    category = callback.data.split(":", 1)[1]
    data = pending_expenses.get(user_id)

    if data is None:
        await callback.answer("Данные устарели, введите трату заново.")
        return

    data["category"] = category

    tx_id = add_transaction(
        raw_description=data["raw_description"],
        amount=data["amount"],
        category=data["category"],
        user_id=user_id,
    )
    pending_expenses.pop(user_id, None)

    text = (
        f"<b>Сохранено!</b> (ID: {tx_id})\n"
        f"{data['amount']:.0f} руб. — {data['category']}\n"
        f"<i>{data['raw_description']}</i>"
    )

    warning = await _check_budget_warning(user_id, category)
    if warning:
        text += f"\n\n⚠️ {warning}"

    await callback.message.edit_text(text, parse_mode="HTML")
    await callback.answer()


# ─── Вспомогательные функции ─────────────────────────────────


def _fmt(n: float) -> str:
    """Форматировать число с пробелом как разделитель тысяч."""
    return f"{n:,.0f}".replace(",", " ")


def _format_summary(title: str, summary: dict) -> str:
    lines = [
        f"<b>{title}</b>\n",
        f"Период: {summary['period']}",
        f"Операций: {summary['count']}",
        f"Общая сумма: <b>{_fmt(summary['total'])} руб.</b>\n",
    ]

    if summary["by_category"]:
        lines.append("<b>По категориям:</b>")
        for cat in summary["by_category"]:
            bar = ">" * max(1, int(cat["percent"] / 8))
            lines.append(f"  {bar} {cat['category']}: {_fmt(cat['total'])} руб. ({cat['percent']}%)")
    else:
        lines.append("Нет данных за этот период.")

    return "\n".join(lines)


# ─── Уведомления (фоновая задача) ─────────────────────────


async def check_notifications():
    """Проверять подписки и бюджеты, отправлять уведомления раз в день."""
    while True:
        try:
            await asyncio.sleep(3600)  # каждый час
            now = datetime.now()
            if now.hour != 10:  # отправляем только в 10:00
                continue

            from database import get_connection
            conn = get_connection()
            cur = conn.cursor()

            # Автосписание просроченных подписок
            from database import process_due_subscriptions
            try:
                processed = process_due_subscriptions()
                for sub in processed:
                    try:
                        await bot.send_message(
                            sub["user_id"],
                            f"💳 Автосписание: <b>{sub['name']}</b> — {sub['amount']} руб.",
                            parse_mode="HTML",
                        )
                    except Exception:
                        pass
            except Exception as e:
                logging.error(f"Auto-sub error: {e}")

            # Все пользователи с подписками
            cur.execute("SELECT DISTINCT user_id FROM subscriptions")
            users = [r[0] for r in cur.fetchall()]

            for uid in users:
                alerts = []

                # Подписки — скоро оплата
                subs = get_subscriptions(uid)
                for s in subs.get("subscriptions", subs) if isinstance(subs, dict) else subs:
                    sub = s if isinstance(s, dict) else s
                    days = sub.get("days_until", 999)
                    if days is not None and 0 <= days <= 2:
                        alerts.append(
                            f"🔔 Подписка <b>{sub['name']}</b> — оплата "
                            f"{'сегодня!' if days == 0 else f'через {days} дн.'} "
                            f"({sub['amount']} руб.)"
                        )

                # Бюджеты — превышение
                budgets = get_budgets(uid)
                for b in budgets:
                    if b["percent"] >= 100:
                        alerts.append(
                            f"🚨 Бюджет <b>{b['category']}</b> превышен! "
                            f"{round(b['spent'])} / {round(b['monthly_limit'])} руб."
                        )
                    elif b["percent"] >= 85:
                        alerts.append(
                            f"⚠️ Бюджет <b>{b['category']}</b> — {b['percent']:.0f}% "
                            f"({round(b['spent'])} / {round(b['monthly_limit'])} руб.)"
                        )

                # Умные уведомления — рост расходов по категориям
                try:
                    from analytics import get_month_comparison
                    cmp = get_month_comparison(uid)
                    for c in cmp.get("by_category", []):
                        prev = c.get("previous", 0)
                        curr = c.get("current", 0)
                        if prev > 500 and curr > prev * 1.3:
                            inc_pct = round((curr - prev) / prev * 100)
                            alerts.append(
                                f"📈 <b>{c['category']}</b>: +{inc_pct}% vs прошлый месяц "
                                f"({round(curr)} vs {round(prev)} руб.)"
                            )
                except Exception as e:
                    logging.error(f"Smart notification error: {e}")

                if alerts and uid:
                    try:
                        text = "📋 <b>Ежедневный отчёт:</b>\n\n" + "\n".join(alerts)
                        await bot.send_message(uid, text, parse_mode="HTML")
                    except Exception:
                        pass

            conn.close()
        except Exception as e:
            logging.error(f"Notification check error: {e}")
            await asyncio.sleep(60)


# ─── Запуск ──────────────────────────────────────────────────


async def main():
    init_db()

    if is_ai_available():
        logging.info("AI-парсер доступен (Groq API)")
    else:
        logging.warning("AI-парсер НЕДОСТУПЕН — умная категоризация не работает")

    # Запуск web-сервера для Mini App
    from web_server import start_web_server
    port = int(os.getenv("PORT", "8080"))
    web_runner = await start_web_server(BOT_TOKEN, port)

    commands = [
        BotCommand(command="start", description="Начать работу"),
        BotCommand(command="help", description="Помощь и команды"),
        BotCommand(command="budget", description="Бюджеты"),
        BotCommand(command="balance", description="Баланс и дневные траты"),
        BotCommand(command="income", description="Записать доход"),
        BotCommand(command="edit", description="Редактировать запись"),
        BotCommand(command="delete", description="Удалить запись"),
        BotCommand(command="goal", description="Цели накоплений"),
        BotCommand(command="sub", description="Подписки"),
        BotCommand(command="convert", description="Конвертер валют"),
        BotCommand(command="export", description="Экспорт CSV"),
    ]
    if WEBAPP_URL:
        commands.insert(2, BotCommand(command="analytics", description="Открыть Mini App"))
    await bot.set_my_commands(commands)

    dp = Dispatcher()
    dp.include_router(router)
    logging.basicConfig(level=logging.INFO)
    logging.info("Бот запущен!")

    # Фоновые уведомления
    notif_task = asyncio.create_task(check_notifications())

    try:
        await dp.start_polling(bot)
    finally:
        notif_task.cancel()
        await web_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
