"""Smart Finance Tracker — Telegram-бот на aiogram 3."""

import asyncio
import logging
import os
import sys
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    BotCommand,
)

from database import init_db, add_transaction, get_all_transactions, delete_transaction
from parser import parse_expense, CATEGORY_KEYWORDS
from analytics import (
    get_summary_this_month,
    get_summary_last_n_days,
    get_top_expenses,
)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    sys.exit("Ошибка: задайте BOT_TOKEN в файле .env")

bot = Bot(token=BOT_TOKEN)
router = Router()

# Хранилище временных данных парсинга (user_id -> parsed result)
pending_expenses: dict[int, dict] = {}

ALL_CATEGORIES = list(CATEGORY_KEYWORDS.keys()) + ["Другое"]


# ─── Команды ────────────────────────────────────────────────


@router.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(
        "Привет! Я — Smart Finance Tracker\n\n"
        "Просто напиши мне свою трату, например:\n"
        "  <i>Купил кофе за 300 рублей</i>\n"
        "  <i>Такси до работы 450</i>\n"
        "  <i>Продукты в Пятёрочке 2500р</i>\n\n"
        "Я автоматически определю сумму и категорию.\n\n"
        "Команды: /help",
        parse_mode="HTML",
    )


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "<b>Команды:</b>\n\n"
        "Просто напиши трату текстом — я сохраню\n"
        "/history — последние операции\n"
        "/month — аналитика за месяц\n"
        "/week — аналитика за неделю\n"
        "/top — топ крупных трат\n"
        "/categories — список категорий\n"
        "/delete &lt;ID&gt; — удалить запись",
        parse_mode="HTML",
    )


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
        date_str = t["created_at"][:10]
        lines.append(
            f"<code>#{t['id']}</code> {date_str} | "
            f"{t['amount']:.0f} руб. | {t['category']}\n"
            f"  <i>{t['raw_description'][:50]}</i>"
        )

    lines.append(f"\nВсего записей: {len(transactions)}")
    lines.append(f"Общая сумма: <b>{total:,.0f} руб.</b>")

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


# ─── Обработка текстовых сообщений (парсинг трат) ───────────


@router.message(F.text)
async def handle_expense_text(message: Message):
    user_id = message.from_user.id
    text = message.text.strip()
    result = parse_expense(text)

    if result is None:
        await message.answer(
            "Не удалось определить сумму. Попробуй указать её явно, например:\n"
            "<i>Кофе 300</i>",
            parse_mode="HTML",
        )
        return

    # Сохраняем во временное хранилище по user_id
    pending_expenses[user_id] = result

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Сохранить", callback_data="save"),
            InlineKeyboardButton(text="Изменить категорию", callback_data="change_cat"),
        ],
        [
            InlineKeyboardButton(text="Отмена", callback_data="cancel"),
        ],
    ])

    await message.answer(
        f"<b>Распознано:</b>\n"
        f"Сумма: <b>{result['amount']:.0f} руб.</b>\n"
        f"Категория: <b>{result['category']}</b>\n\n"
        f"Сохранить?",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


# ─── Callback-обработчики (inline-кнопки) ───────────────────


@router.callback_query(F.data == "save")
async def cb_save(callback: CallbackQuery):
    user_id = callback.from_user.id
    data = pending_expenses.pop(user_id, None)
    if data is None:
        await callback.answer("Данные устарели, введите трату заново.")
        return

    tx_id = add_transaction(
        raw_description=data["raw_description"],
        amount=data["amount"],
        category=data["category"],
        user_id=user_id,
    )

    await callback.message.edit_text(
        f"<b>Сохранено!</b> (ID: {tx_id})\n"
        f"{data['amount']:.0f} руб. — {data['category']}\n"
        f"<i>{data['raw_description']}</i>",
        parse_mode="HTML",
    )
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

    # Строим клавиатуру с категориями (по 2 в ряд)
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

    # Сохраняем сразу
    tx_id = add_transaction(
        raw_description=data["raw_description"],
        amount=data["amount"],
        category=data["category"],
        user_id=user_id,
    )
    pending_expenses.pop(user_id, None)

    await callback.message.edit_text(
        f"<b>Сохранено!</b> (ID: {tx_id})\n"
        f"{data['amount']:.0f} руб. — {data['category']}\n"
        f"<i>{data['raw_description']}</i>",
        parse_mode="HTML",
    )
    await callback.answer()


# ─── Вспомогательные функции ─────────────────────────────────


def _format_summary(title: str, summary: dict) -> str:
    lines = [
        f"<b>{title}</b>\n",
        f"Период: {summary['period']}",
        f"Операций: {summary['count']}",
        f"Общая сумма: <b>{summary['total']:,.0f} руб.</b>\n",
    ]

    if summary["by_category"]:
        lines.append("<b>По категориям:</b>")
        for cat in summary["by_category"]:
            bar = ">" * max(1, int(cat["percent"] / 8))
            lines.append(f"  {bar} {cat['category']}: {cat['total']:,.0f} руб. ({cat['percent']}%)")
    else:
        lines.append("Нет данных за этот период.")

    return "\n".join(lines)


# ─── Запуск ──────────────────────────────────────────────────


async def main():
    init_db()

    # Регистрируем команды в меню Telegram
    await bot.set_my_commands([
        BotCommand(command="start", description="Начать работу"),
        BotCommand(command="help", description="Помощь и команды"),
        BotCommand(command="history", description="История операций"),
        BotCommand(command="month", description="Аналитика за месяц"),
        BotCommand(command="week", description="Аналитика за неделю"),
        BotCommand(command="top", description="Топ крупных трат"),
        BotCommand(command="categories", description="Список категорий"),
        BotCommand(command="delete", description="Удалить запись"),
    ])

    dp = Dispatcher()
    dp.include_router(router)
    logging.basicConfig(level=logging.INFO)
    logging.info("Бот запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
