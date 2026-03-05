"""Smart Finance Tracker — Telegram-бот на aiogram 3."""

import asyncio
import io
import logging
import os
import re
import sys
import tempfile
from dotenv import load_dotenv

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
)

from database import init_db, add_transaction, get_all_transactions, delete_transaction
from parser import parse_expense, parse_multiple_expenses, CATEGORY_KEYWORDS
from ai_parser import is_ai_available, ai_parse_expenses, ai_parse_photo, last_ai_error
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
        "  <i>Гречка 300 и пиво 200</i>\n\n"
        "Я автоматически определю сумму и категорию.\n\n"
        "Также принимаю голосовые и фото чеков!\n\n"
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
        "/delete &lt;ID&gt; — удалить запись\n\n"
        "<b>Можно и без команд:</b>\n"
        "  <i>«аналитика за неделю»</i>\n"
        "  <i>«траты за месяц»</i>\n"
        "  <i>«покажи историю»</i>\n"
        "  <i>«топ трат»</i>\n\n"
        "Также принимаю голосовые и фото чеков!",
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


@router.message(Command("ai_status"))
async def cmd_ai_status(message: Message):
    """Диагностика AI-парсера."""
    from ai_parser import last_ai_error, ANTHROPIC_API_KEY, TEXT_MODEL
    if is_ai_available():
        key_preview = ANTHROPIC_API_KEY[:8] + "..." + ANTHROPIC_API_KEY[-4:] if len(ANTHROPIC_API_KEY) > 12 else "короткий"
        status = f"AI доступен\nКлюч: {key_preview}\nМодель: {TEXT_MODEL}"
        # Пробуем тестовый запрос
        test = ai_parse_expenses("кофе 300")
        if test:
            status += f"\nТест: OK — {test}"
        else:
            from ai_parser import last_ai_error as err
            status += f"\nТест: ОШИБКА\n{err or 'неизвестная'}"
    else:
        status = "AI НЕДОСТУПЕН\nПричина: ANTHROPIC_API_KEY не задан или anthropic не установлен"

    await message.answer(f"<b>Статус AI:</b>\n<code>{status}</code>", parse_mode="HTML")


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


# ─── Обработка фото (чеки) ─────────────────────────────────────


@router.message(F.photo)
async def handle_photo(message: Message):
    """Обработка фото — распознаём чек через AI."""
    if not is_ai_available():
        await message.answer(
            "Распознавание фото недоступно (не задан ANTHROPIC_API_KEY).\n"
            "Напишите траты текстом.",
        )
        return

    await message.answer("Анализирую фото...")

    try:
        # Берём фото максимального размера
        photo = message.photo[-1]
        file = await bot.get_file(photo.file_id)
        file_bytes = await bot.download_file(file.file_path)
        photo_data = file_bytes.read()

        items = ai_parse_photo(photo_data)
    except Exception as e:
        logging.error(f"Ошибка обработки фото: {e}", exc_info=True)
        await message.answer(
            f"Ошибка AI при распознавании фото:\n<code>{type(e).__name__}: {e}</code>\n\n"
            "Попробуйте написать траты текстом.",
            parse_mode="HTML",
        )
        return

    if not items:
        await message.answer(
            "Не удалось распознать траты на фото.\n"
            "Принимаю: чеки, скриншоты переписок с ценами, выписки из банка.\n"
            "Попробуйте отправить фото покрупнее или напишите текстом."
        )
        return

    await _save_multiple_expenses(message, items)


# ─── Обработка голосовых сообщений ─────────────────────────────


async def _transcribe_voice(message: Message) -> str | None:
    """Скачать голосовое, конвертировать OGG->WAV, распознать текст."""
    voice = message.voice
    file = await bot.get_file(voice.file_id)
    file_bytes = await bot.download_file(file.file_path)

    # Сохраняем во временный файл (pydub надёжнее работает с файлами)
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as ogg_file:
        ogg_file.write(file_bytes.read())
        ogg_path = ogg_file.name

    try:
        # Конвертируем OGG -> WAV через pydub + ffmpeg
        audio = AudioSegment.from_file(ogg_path, format="ogg")
        wav_path = ogg_path.replace(".ogg", ".wav")
        audio.export(wav_path, format="wav")

        # Распознаём через Google Speech Recognition (бесплатно)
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
        # Чистим временные файлы
        for p in [ogg_path, ogg_path.replace(".ogg", ".wav")]:
            try:
                os.unlink(p)
            except OSError:
                pass


@router.message(F.voice)
async def handle_voice(message: Message):
    """Обработка голосовых сообщений — распознаём и обрабатываем как текст."""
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

    user_id = message.from_user.id

    # Проверяем, не запрос ли это аналитики
    intent = _detect_query_intent(text)
    if intent == "week":
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await cmd_week(message)
        return
    elif intent == "month":
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await cmd_month(message)
        return
    elif intent == "history":
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await cmd_history(message)
        return
    elif intent == "top":
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await cmd_top(message)
        return
    elif intent == "categories":
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await cmd_categories(message)
        return
    elif intent == "help":
        await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")
        await cmd_help(message)
        return

    await message.answer(f"Распознано: <i>{text}</i>", parse_mode="HTML")

    # Пробуем AI-парсинг
    if is_ai_available():
        items = ai_parse_expenses(text)
        if items:
            await _save_multiple_expenses(message, items)
            return
        from ai_parser import last_ai_error
        if last_ai_error:
            logging.warning(f"AI ошибка (voice): {last_ai_error}")

    # Fallback: локальный парсер
    items = parse_multiple_expenses(text)
    if items:
        await _save_multiple_expenses(message, items)
        return

    await message.answer("Не удалось определить сумму. Попробуй указать её явно.")


# ─── Распознавание текстовых запросов ─────────────────────────

# Паттерны для распознавания запросов (без slash-команд)
_QUERY_PATTERNS: list[tuple[str, str]] = [
    # Аналитика за неделю
    (r"(?:аналитик|стат[иі]стик|трат|расход|отчёт|отчет).*(?:недел|7\s*дн)", "week"),
    (r"(?:за\s+недел|за\s+7\s*дн)", "week"),
    (r"(?:недел).*(?:аналитик|стат|трат|расход|отчёт|отчет)", "week"),
    # Аналитика за месяц
    (r"(?:аналитик|стат[иі]стик|трат|расход|отчёт|отчет).*(?:месяц|30\s*дн)", "month"),
    (r"(?:за\s+месяц|за\s+30\s*дн)", "month"),
    (r"(?:месяц).*(?:аналитик|стат|трат|расход|отчёт|отчет)", "month"),
    # История
    (r"(?:истори|послед|покажи.*(?:запис|операц|трат))", "history"),
    (r"(?:мои\s+(?:трат|расход|операц|запис))", "history"),
    (r"(?:все\s+(?:трат|расход|операц|запис))", "history"),
    # Топ
    (r"(?:топ|крупн|больш).*(?:трат|расход|покуп)", "top"),
    (r"(?:самые\s+(?:дорог|крупн|больш))", "top"),
    # Категории
    (r"(?:категори|список\s+категори|какие\s+категори)", "categories"),
    # Помощь
    (r"(?:помо[гщ]|что\s+(?:ты\s+)?умеешь|как\s+пользовать|команд)", "help"),
]


def _detect_query_intent(text: str) -> str | None:
    """Определяет, является ли текст запросом аналитики/истории."""
    lower = text.lower().strip()
    for pattern, intent in _QUERY_PATTERNS:
        if re.search(pattern, lower):
            return intent
    return None


# ─── Сохранение нескольких трат ────────────────────────────────


async def _save_multiple_expenses(message: Message, items: list[dict]):
    """Сохранить список трат и показать результат."""
    user_id = message.from_user.id

    if len(items) == 1:
        # Одна трата — показываем с кнопками подтверждения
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

    # Несколько трат — показываем с кнопками "Сохранить все" / "Отмена"
    pending_expenses[user_id] = items  # сохраняем список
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


# ─── Обработка текстовых сообщений (парсинг трат) ───────────


@router.message(F.text)
async def handle_expense_text(message: Message):
    user_id = message.from_user.id
    text = message.text.strip()

    # Сначала проверяем, не запрос ли это аналитики/истории
    intent = _detect_query_intent(text)
    if intent == "week":
        await cmd_week(message)
        return
    elif intent == "month":
        await cmd_month(message)
        return
    elif intent == "history":
        await cmd_history(message)
        return
    elif intent == "top":
        await cmd_top(message)
        return
    elif intent == "categories":
        await cmd_categories(message)
        return
    elif intent == "help":
        await cmd_help(message)
        return

    # Пробуем AI-парсинг (множественные траты + умная категоризация)
    if is_ai_available():
        items = ai_parse_expenses(text)
        if items:
            await _save_multiple_expenses(message, items)
            return
        from ai_parser import last_ai_error
        if last_ai_error:
            logging.warning(f"AI ошибка: {last_ai_error} | текст: {text[:80]}")

    # Fallback: локальный парсер с поддержкой списков
    items = parse_multiple_expenses(text)
    if items:
        await _save_multiple_expenses(message, items)
        return

    # Ничего не распознано
    await message.answer(
        "Не удалось определить сумму. Попробуй указать её явно, например:\n"
        "<i>Кофе 300</i>\n"
        "<i>Гречка 300 и пиво 200</i>",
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

    # Если это список (не должно быть, но на всякий случай)
    if isinstance(data, list):
        data = data[0]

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
    for item in data:
        tx_id = add_transaction(
            raw_description=item["raw_description"],
            amount=item["amount"],
            category=item["category"],
            user_id=user_id,
        )
        lines.append(f"#{tx_id} {item['raw_description'][:40]} — {item['amount']:.0f} руб. [{item['category']}]")
        total += item["amount"]

    lines.append(f"\n<b>Итого: {_fmt(total)} руб.</b>")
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


def _fmt(n: float) -> str:
    """Форматировать число с пробелом как разделитель тысяч (русская конвенция)."""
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


# ─── Запуск ──────────────────────────────────────────────────


async def main():
    init_db()

    # Проверяем доступность AI
    if is_ai_available():
        logging.info("AI-парсер доступен (Anthropic API)")
    else:
        logging.warning("AI-парсер НЕДОСТУПЕН — фото и умная категоризация не работают!")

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
