"""AI-парсер: категоризация трат через Groq (бесплатно, Llama 3.3 70B + Vision)."""

import base64
import json
import logging
import os
import re

try:
    from groq import Groq
    HAS_GROQ = True
except ImportError:
    HAS_GROQ = False
    logging.warning("groq не установлен — AI-парсер недоступен")

from parser import CATEGORY_KEYWORDS

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
ALL_CATEGORIES = list(CATEGORY_KEYWORDS.keys()) + ["Другое"]

TEXT_MODEL = "llama-3.3-70b-versatile"
VISION_MODEL = "llama-3.2-11b-vision-preview"

# Последняя ошибка AI — для диагностики
last_ai_error: str | None = None


def is_ai_available() -> bool:
    """Проверить, доступен ли AI-парсер."""
    return HAS_GROQ and bool(GROQ_API_KEY)


def _get_client():
    return Groq(api_key=GROQ_API_KEY)


def _categories_str() -> str:
    return ", ".join(ALL_CATEGORIES)


def ai_parse_expenses(text: str) -> list[dict] | None:
    """
    Распарсить одну или несколько трат из текста с помощью Groq/Llama.
    Возвращает список: [{raw_description, amount, category}, ...]
    Возвращает None при ошибке API.
    """
    global last_ai_error
    if not is_ai_available():
        last_ai_error = "GROQ_API_KEY не задан"
        return None

    raw = ""
    try:
        client = _get_client()
        response = client.chat.completions.create(
            model=TEXT_MODEL,
            max_tokens=1024,
            temperature=0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Ты — парсер финансовых трат. Из текста пользователя извлеки ВСЕ траты.\n"
                        "Для каждой траты определи: описание, сумму, категорию.\n"
                        f"Категории: {_categories_str()}\n\n"
                        "Ответь ТОЛЬКО валидным JSON-массивом, без markdown, без пояснений.\n"
                        'Формат: [{"description": "...", "amount": число, "category": "..."}]\n'
                        "ВАЖНО: amount должен быть ЦЕЛЫМ ЧИСЛОМ (например 1000, а не 1.000).\n"
                        "Если трат несколько — верни несколько объектов в массиве.\n"
                        "Если сумму определить нельзя — пропусти эту трату.\n"
                        "Категория должна быть СТРОГО одна из списка выше.\n"
                        "Примеры: пиво → Алкоголь, вино → Алкоголь, водка → Алкоголь."
                    ),
                },
                {"role": "user", "content": text},
            ],
        )

        raw = response.choices[0].message.content.strip()
        # Убираем возможные markdown-обёртки
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)

        items = json.loads(raw)
        if not isinstance(items, list):
            items = [items]

        results = []
        for item in items:
            amount = item.get("amount")
            if not amount or amount <= 0:
                continue
            category = item.get("category", "Другое")
            if category not in ALL_CATEGORIES:
                category = "Другое"
            results.append({
                "raw_description": item.get("description", text)[:200],
                "amount": float(amount),
                "category": category,
            })

        if results:
            last_ai_error = None
            return results
        else:
            last_ai_error = f"API ответил, но 0 трат. Ответ: {raw[:300]}"
            logging.warning(f"AI вернул 0 трат. raw={raw[:300]}")
            return None

    except json.JSONDecodeError as e:
        last_ai_error = f"JSON ошибка: {e}. Ответ: {raw[:200]}"
        logging.error(f"AI JSON error: {e}", exc_info=True)
        return None
    except Exception as e:
        last_ai_error = f"{type(e).__name__}: {e}"
        logging.error(f"AI parse error: {e}", exc_info=True)
        return None


def ai_parse_photo(photo_bytes: bytes) -> list[dict] | None:
    """
    Распознать траты с фото чека через Groq Vision (Llama 3.2 Vision).
    Возвращает список: [{raw_description, amount, category}, ...]
    """
    global last_ai_error
    if not is_ai_available():
        last_ai_error = "GROQ_API_KEY не задан"
        return None

    raw = ""
    try:
        client = _get_client()
        b64 = base64.b64encode(photo_bytes).decode("utf-8")

        response = client.chat.completions.create(
            model=VISION_MODEL,
            max_tokens=2048,
            temperature=0,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Ты — парсер финансовых трат из изображений.\n"
                                "Извлеки ВСЕ траты/покупки с ценами из этого изображения.\n"
                                "Это может быть: чек, скриншот переписки, выписка из банка.\n"
                                f"Категории: {_categories_str()}\n\n"
                                "Ответь ТОЛЬКО валидным JSON-массивом, без markdown, без пояснений.\n"
                                '[{"description": "...", "amount": число, "category": "..."}]\n'
                                "amount — ЦЕЛОЕ ЧИСЛО. Категория — СТРОГО из списка.\n"
                                "Если трат нет — верни []"
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{b64}",
                            },
                        },
                    ],
                }
            ],
        )

        raw = response.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)

        items = json.loads(raw)
        if not isinstance(items, list):
            items = [items]

        results = []
        for item in items:
            amount = item.get("amount")
            if not amount or amount <= 0:
                continue
            category = item.get("category", "Другое")
            if category not in ALL_CATEGORIES:
                category = "Другое"
            results.append({
                "raw_description": item.get("description", "Товар")[:200],
                "amount": float(amount),
                "category": category,
            })

        if results:
            last_ai_error = None
            return results
        else:
            last_ai_error = f"Фото: 0 трат. Ответ: {raw[:300]}"
            return None

    except Exception as e:
        last_ai_error = f"Фото: {type(e).__name__}: {e}"
        logging.error(f"AI photo parse error: {e}", exc_info=True)
        return None
