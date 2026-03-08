"""Валидация Telegram Web App initData (HMAC-SHA256)."""

import hashlib
import hmac
import json
import urllib.parse


def validate_init_data(init_data: str, bot_token: str) -> dict | None:
    """
    Проверить подпись initData от Telegram Web App.
    Возвращает данные пользователя (dict) или None если невалидно.

    Алгоритм:
    1. Парсим query string
    2. Извлекаем hash
    3. Сортируем остальные параметры по ключу
    4. Формируем data_check_string
    5. Сравниваем HMAC-SHA256
    """
    if not init_data or not bot_token:
        return None

    try:
        parsed = urllib.parse.parse_qs(init_data, keep_blank_values=True)
        received_hash = parsed.pop("hash", [None])[0]
        if not received_hash:
            return None

        # Собираем data_check_string: отсортированные key=value через \n
        data_pairs = []
        for key in sorted(parsed.keys()):
            data_pairs.append(f"{key}={parsed[key][0]}")
        data_check_string = "\n".join(data_pairs)

        # Секретный ключ = HMAC-SHA256("WebAppData", bot_token)
        secret_key = hmac.new(
            b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256
        ).digest()

        # Проверяем подпись
        computed_hash = hmac.new(
            secret_key, data_check_string.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(computed_hash, received_hash):
            return None

        # Извлекаем user
        user_str = parsed.get("user", [None])[0]
        if user_str:
            return json.loads(user_str)
        return None

    except Exception:
        return None
