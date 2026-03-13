"""Модуль для работы с базой данных (PostgreSQL или SQLite)."""

import os
import logging
from datetime import datetime
from pathlib import Path

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

# Определяем режим работы
USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    import psycopg2
    import psycopg2.extras
    logging.info("Используем PostgreSQL")
else:
    import sqlite3
    logging.info("DATABASE_URL не задан — используем SQLite")

DB_PATH = Path(__file__).parent / "finance.db"


def get_connection():
    """Создать подключение к базе данных."""
    if USE_POSTGRES:
        return psycopg2.connect(DATABASE_URL)
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn


def _ph(n: int = 1) -> str:
    """Вернуть плейсхолдер(ы) для параметров: %s для PG, ? для SQLite."""
    p = "%s" if USE_POSTGRES else "?"
    return ", ".join([p] * n)


def init_db():
    """Инициализировать базу данных — создать таблицы, если их нет."""
    conn = get_connection()
    cur = conn.cursor()

    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL,
                raw_description TEXT NOT NULL,
                amount DOUBLE PRECISION NOT NULL,
                category TEXT NOT NULL,
                notes TEXT DEFAULT ''
            )
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_transactions_user_id
            ON transactions(user_id)
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL,
                raw_description TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                notes TEXT DEFAULT ''
            )
        """)
        # Миграция: добавить user_id если таблица уже существует без неё
        cur.execute("PRAGMA table_info(transactions)")
        columns = [row[1] if isinstance(row, tuple) else row["name"] for row in cur.fetchall()]
        if "user_id" not in columns:
            cur.execute("ALTER TABLE transactions ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_transactions_user_id
            ON transactions(user_id)
        """)

    # Таблица бюджетов
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS budgets (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                category TEXT NOT NULL,
                monthly_limit DOUBLE PRECISION NOT NULL,
                UNIQUE(user_id, category)
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                monthly_limit REAL NOT NULL,
                UNIQUE(user_id, category)
            )
        """)

    # Таблица целей
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS goals (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                target_amount DOUBLE PRECISION NOT NULL,
                saved_amount DOUBLE PRECISION NOT NULL DEFAULT 0,
                deadline DATE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                UNIQUE(user_id, name)
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                target_amount REAL NOT NULL,
                saved_amount REAL NOT NULL DEFAULT 0,
                deadline TEXT,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, name)
            )
        """)

    # Таблица подписок
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                amount DOUBLE PRECISION NOT NULL,
                frequency TEXT NOT NULL DEFAULT 'monthly',
                next_payment DATE NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                UNIQUE(user_id, name)
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                amount REAL NOT NULL,
                frequency TEXT NOT NULL DEFAULT 'monthly',
                next_payment TEXT NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, name)
            )
        """)

    # Таблица челленджей
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS challenges (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                type TEXT NOT NULL,
                target_value DOUBLE PRECISION NOT NULL,
                category TEXT,
                duration_days INTEGER NOT NULL DEFAULT 7,
                started_at TIMESTAMP NOT NULL DEFAULT NOW(),
                completed_at TIMESTAMP,
                status TEXT NOT NULL DEFAULT 'active'
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS challenges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                type TEXT NOT NULL,
                target_value REAL NOT NULL,
                category TEXT,
                duration_days INTEGER NOT NULL DEFAULT 7,
                started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at DATETIME,
                status TEXT NOT NULL DEFAULT 'active'
            )
        """)

    # Таблица достижений
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS achievements (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                challenge_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                earned_at TIMESTAMP NOT NULL DEFAULT NOW(),
                points INTEGER NOT NULL DEFAULT 10
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS achievements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                challenge_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                earned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                points INTEGER NOT NULL DEFAULT 10
            )
        """)

    # Таблица вкладов
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS deposits (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                bank TEXT NOT NULL,
                amount DOUBLE PRECISION NOT NULL,
                rate DOUBLE PRECISION NOT NULL,
                months INTEGER NOT NULL,
                cap BOOLEAN NOT NULL DEFAULT FALSE,
                daily_income DOUBLE PRECISION NOT NULL DEFAULT 0,
                monthly_income DOUBLE PRECISION NOT NULL DEFAULT 0,
                total_interest DOUBLE PRECISION NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS deposits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                bank TEXT NOT NULL,
                amount REAL NOT NULL,
                rate REAL NOT NULL,
                months INTEGER NOT NULL,
                cap INTEGER NOT NULL DEFAULT 0,
                daily_income REAL NOT NULL DEFAULT 0,
                monthly_income REAL NOT NULL DEFAULT 0,
                total_interest REAL NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Таблица алертов
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                rule_type TEXT NOT NULL,
                category TEXT,
                threshold DOUBLE PRECISION NOT NULL,
                period TEXT NOT NULL DEFAULT 'month',
                enabled BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                rule_type TEXT NOT NULL,
                category TEXT,
                threshold DOUBLE PRECISION NOT NULL,
                period TEXT NOT NULL DEFAULT 'month',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Таблица кошельков
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS wallets (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                wallet_type TEXT NOT NULL DEFAULT 'card',
                balance DOUBLE PRECISION NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'RUB',
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS wallets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                wallet_type TEXT NOT NULL DEFAULT 'card',
                balance REAL NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'RUB',
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Таблица переводов
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                from_wallet_id INTEGER NOT NULL,
                to_wallet_id INTEGER NOT NULL,
                amount DOUBLE PRECISION NOT NULL,
                notes TEXT DEFAULT '',
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                from_wallet_id INTEGER NOT NULL,
                to_wallet_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                notes TEXT DEFAULT '',
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Таблица шаблонов
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS templates (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                description TEXT NOT NULL,
                amount DOUBLE PRECISION NOT NULL,
                category TEXT NOT NULL,
                is_income BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                is_income INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Таблица PIN-кодов
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pins (
                user_id BIGINT PRIMARY KEY,
                pin_hash TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pins (
                user_id INTEGER PRIMARY KEY,
                pin_hash TEXT NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Shopping list
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS shopping_items (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                price DOUBLE PRECISION NOT NULL DEFAULT 0,
                checked INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS shopping_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                price REAL NOT NULL DEFAULT 0,
                checked INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Debts
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS debts (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                person TEXT NOT NULL,
                amount DOUBLE PRECISION NOT NULL,
                direction TEXT NOT NULL DEFAULT 'owe',
                note TEXT DEFAULT '',
                is_paid INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS debts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                person TEXT NOT NULL,
                amount REAL NOT NULL,
                direction TEXT NOT NULL DEFAULT 'owe',
                note TEXT DEFAULT '',
                is_paid INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # Миграция: tags column в transactions
    try:
        if USE_POSTGRES:
            cur.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS tags TEXT DEFAULT ''")
        else:
            cur.execute("PRAGMA table_info(transactions)")
            cols = [row[1] if isinstance(row, tuple) else row["name"] for row in cur.fetchall()]
            if "tags" not in cols:
                cur.execute("ALTER TABLE transactions ADD COLUMN tags TEXT DEFAULT ''")
    except Exception:
        pass

    conn.commit()
    cur.close()
    conn.close()


def get_all_user_ids() -> list[int]:
    """Получить список всех уникальных user_id из транзакций."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT user_id FROM transactions WHERE user_id > 0")
    ids = [r[0] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return ids


def add_transaction(raw_description: str, amount: float, category: str, notes: str = "", user_id: int = 0) -> int:
    """Добавить транзакцию в базу данных. Возвращает id записи."""
    conn = get_connection()
    cur = conn.cursor()

    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO transactions (user_id, created_at, raw_description, amount, category, notes) "
            f"VALUES ({_ph(6)}) RETURNING id",
            (user_id, datetime.now(), raw_description, amount, category, notes),
        )
        tx_id = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO transactions (user_id, created_at, raw_description, amount, category, notes) "
            f"VALUES ({_ph(6)})",
            (user_id, datetime.now().isoformat(), raw_description, amount, category, notes),
        )
        tx_id = cur.lastrowid

    conn.commit()
    cur.close()
    conn.close()
    return tx_id


def get_all_transactions(user_id: int = 0) -> list[dict]:
    """Получить все транзакции конкретного пользователя."""
    conn = get_connection()

    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()

    cur.execute(
        f"SELECT * FROM transactions WHERE user_id = {_ph()} ORDER BY created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def get_transactions_by_period(start_date: str, end_date: str, user_id: int = 0) -> list[dict]:
    """Получить транзакции за период (формат дат: YYYY-MM-DD)."""
    conn = get_connection()

    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(
            f"SELECT * FROM transactions WHERE user_id = {_ph()} AND created_at::date BETWEEN {_ph()} AND {_ph()} ORDER BY created_at DESC",
            (user_id, start_date, end_date),
        )
    else:
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM transactions WHERE user_id = {_ph()} AND date(created_at) BETWEEN {_ph()} AND {_ph()} ORDER BY created_at DESC",
            (user_id, start_date, end_date),
        )

    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def get_transactions_by_category(category: str, user_id: int = 0) -> list[dict]:
    """Получить транзакции по категории."""
    conn = get_connection()

    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()

    cur.execute(
        f"SELECT * FROM transactions WHERE user_id = {_ph()} AND category = {_ph()} ORDER BY created_at DESC",
        (user_id, category),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def update_transaction(tx_id: int, user_id: int, **kwargs) -> bool:
    """Обновить поля транзакции. Допустимые поля: amount, category, raw_description."""
    allowed = {"amount", "category", "raw_description"}
    fields = {k: v for k, v in kwargs.items() if k in allowed and v is not None}
    if not fields:
        return False

    conn = get_connection()
    cur = conn.cursor()
    set_parts = []
    values = []
    for k, v in fields.items():
        set_parts.append(f"{k} = {_ph()}")
        values.append(v)
    values.extend([tx_id, user_id])

    cur.execute(
        f"UPDATE transactions SET {', '.join(set_parts)} WHERE id = {_ph()} AND user_id = {_ph()}",
        tuple(values),
    )
    updated = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return updated


def delete_transaction(tx_id: int, user_id: int = 0) -> bool:
    """Удалить транзакцию по id (только свою). Возвращает True если запись была удалена."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM transactions WHERE id = {_ph()} AND user_id = {_ph()}",
        (tx_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


def search_transactions(user_id: int, query: str, limit: int = 50) -> list[dict]:
    """Поиск по описанию и заметкам транзакций."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(
            f"SELECT * FROM transactions WHERE user_id = {_ph()} "
            f"AND (LOWER(raw_description) LIKE {_ph()} OR LOWER(notes) LIKE {_ph()} OR LOWER(category) LIKE {_ph()}) "
            f"ORDER BY created_at DESC LIMIT {_ph()}",
            (user_id, f"%{query.lower()}%", f"%{query.lower()}%", f"%{query.lower()}%", limit),
        )
    else:
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM transactions WHERE user_id = {_ph()} "
            f"AND (LOWER(raw_description) LIKE {_ph()} OR LOWER(notes) LIKE {_ph()} OR LOWER(category) LIKE {_ph()}) "
            f"ORDER BY created_at DESC LIMIT {_ph()}",
            (user_id, f"%{query.lower()}%", f"%{query.lower()}%", f"%{query.lower()}%", limit),
        )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


# ─── Бюджеты ──────────────────────────────────────────────────


def set_budget(user_id: int, category: str, monthly_limit: float):
    """Установить месячный бюджет для категории."""
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO budgets (user_id, category, monthly_limit) VALUES ({_ph(3)}) "
            f"ON CONFLICT (user_id, category) DO UPDATE SET monthly_limit = {_ph()}",
            (user_id, category, monthly_limit, monthly_limit),
        )
    else:
        cur.execute(
            f"INSERT OR REPLACE INTO budgets (user_id, category, monthly_limit) VALUES ({_ph(3)})",
            (user_id, category, monthly_limit),
        )
    conn.commit()
    cur.close()
    conn.close()


def get_budgets(user_id: int) -> list[dict]:
    """Получить все бюджеты пользователя."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT category, monthly_limit FROM budgets WHERE user_id = {_ph()} ORDER BY category",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def delete_budget(user_id: int, category: str) -> bool:
    """Удалить бюджет для категории."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM budgets WHERE user_id = {_ph()} AND category = {_ph()}",
        (user_id, category),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


# ─── Цели ────────────────────────────────────────────────────


def add_goal(user_id: int, name: str, target_amount: float, deadline: str = None) -> int:
    """Создать цель накопления. Возвращает id."""
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO goals (user_id, name, target_amount, deadline) VALUES ({_ph(4)}) RETURNING id",
            (user_id, name, target_amount, deadline),
        )
        gid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO goals (user_id, name, target_amount, deadline) VALUES ({_ph(4)})",
            (user_id, name, target_amount, deadline),
        )
        gid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return gid


def get_goals(user_id: int) -> list[dict]:
    """Получить все цели пользователя."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM goals WHERE user_id = {_ph()} ORDER BY created_at",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def add_to_goal(user_id: int, name: str, amount: float) -> bool:
    """Пополнить цель. Возвращает True если цель найдена."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"UPDATE goals SET saved_amount = saved_amount + {_ph()} WHERE user_id = {_ph()} AND name = {_ph()}",
        (amount, user_id, name),
    )
    updated = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return updated


def delete_goal(user_id: int, name: str) -> bool:
    """Удалить цель."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM goals WHERE user_id = {_ph()} AND name = {_ph()}",
        (user_id, name),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


# ─── Подписки ────────────────────────────────────────────────


def add_subscription(user_id: int, name: str, amount: float, frequency: str = "monthly", next_payment: str = None) -> int:
    """Добавить подписку. Возвращает id."""
    if not next_payment:
        from datetime import timedelta
        days = {"monthly": 30, "yearly": 365, "weekly": 7}.get(frequency, 30)
        next_payment = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")

    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO subscriptions (user_id, name, amount, frequency, next_payment) VALUES ({_ph(5)}) "
            f"ON CONFLICT (user_id, name) DO UPDATE SET amount = {_ph()}, frequency = {_ph()}, next_payment = {_ph()} "
            f"RETURNING id",
            (user_id, name, amount, frequency, next_payment, amount, frequency, next_payment),
        )
        sid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT OR REPLACE INTO subscriptions (user_id, name, amount, frequency, next_payment) VALUES ({_ph(5)})",
            (user_id, name, amount, frequency, next_payment),
        )
        sid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return sid


def get_subscriptions(user_id: int) -> list[dict]:
    """Получить все подписки пользователя."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM subscriptions WHERE user_id = {_ph()} ORDER BY next_payment",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def delete_subscription(user_id: int, name: str) -> bool:
    """Удалить подписку."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM subscriptions WHERE user_id = {_ph()} AND name = {_ph()}",
        (user_id, name),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


def renew_subscription(user_id: int, sub_id: int, new_date: str) -> bool:
    """Продлить подписку — обновить дату следующей оплаты."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"UPDATE subscriptions SET next_payment = {_ph()} WHERE id = {_ph()} AND user_id = {_ph()}",
        (new_date, sub_id, user_id),
    )
    updated = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return updated


# ─── Календарь ────────────────────────────────────────────────


def get_daily_totals(user_id: int, days: int = 365) -> list[dict]:
    """Суммы расходов по дням за последние N дней."""
    from datetime import timedelta
    start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(
            f"SELECT created_at::date AS date, SUM(amount) AS total "
            f"FROM transactions WHERE user_id = {_ph()} AND amount > 0 AND created_at::date >= {_ph()} "
            f"GROUP BY created_at::date ORDER BY date",
            (user_id, start),
        )
    else:
        cur = conn.cursor()
        cur.execute(
            f"SELECT date(created_at) AS date, SUM(amount) AS total "
            f"FROM transactions WHERE user_id = {_ph()} AND amount > 0 AND date(created_at) >= {_ph()} "
            f"GROUP BY date(created_at) ORDER BY date",
            (user_id, start),
        )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d["date"] = str(d["date"])
        result.append(d)
    return result


def get_transactions_for_date(user_id: int, date_str: str) -> list[dict]:
    """Транзакции за конкретную дату."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(
            f"SELECT * FROM transactions WHERE user_id = {_ph()} AND created_at::date = {_ph()} ORDER BY created_at",
            (user_id, date_str),
        )
    else:
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM transactions WHERE user_id = {_ph()} AND date(created_at) = {_ph()} ORDER BY created_at",
            (user_id, date_str),
        )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


# ─── Челленджи ────────────────────────────────────────────────


def create_challenge(user_id: int, challenge_type: str, target_value: float,
                     category: str = None, duration_days: int = 7) -> int:
    """Создать челлендж. Возвращает id."""
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO challenges (user_id, type, target_value, category, duration_days) "
            f"VALUES ({_ph(5)}) RETURNING id",
            (user_id, challenge_type, target_value, category, duration_days),
        )
        cid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO challenges (user_id, type, target_value, category, duration_days) "
            f"VALUES ({_ph(5)})",
            (user_id, challenge_type, target_value, category, duration_days),
        )
        cid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return cid


def get_active_challenges(user_id: int) -> list[dict]:
    """Активные челленджи пользователя."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM challenges WHERE user_id = {_ph()} AND status = 'active' ORDER BY started_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def get_completed_challenges(user_id: int) -> list[dict]:
    """Выполненные челленджи."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM challenges WHERE user_id = {_ph()} AND status = 'completed' ORDER BY completed_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def update_challenge_status(challenge_id: int, status: str) -> bool:
    """Обновить статус челленджа."""
    conn = get_connection()
    cur = conn.cursor()
    if status == "completed":
        cur.execute(
            f"UPDATE challenges SET status = {_ph()}, completed_at = {_ph()} WHERE id = {_ph()}",
            (status, datetime.now().isoformat(), challenge_id),
        )
    else:
        cur.execute(
            f"UPDATE challenges SET status = {_ph()} WHERE id = {_ph()}",
            (status, challenge_id),
        )
    updated = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return updated


def add_achievement(user_id: int, challenge_id: int, name: str, points: int = 10) -> int:
    """Добавить достижение."""
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO achievements (user_id, challenge_id, name, points) VALUES ({_ph(4)}) RETURNING id",
            (user_id, challenge_id, name, points),
        )
        aid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO achievements (user_id, challenge_id, name, points) VALUES ({_ph(4)})",
            (user_id, challenge_id, name, points),
        )
        aid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return aid


def get_achievements(user_id: int) -> list[dict]:
    """Получить все достижения."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM achievements WHERE user_id = {_ph()} ORDER BY earned_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def get_total_points(user_id: int) -> int:
    """Сумма очков достижений."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"SELECT COALESCE(SUM(points), 0) FROM achievements WHERE user_id = {_ph()}",
        (user_id,),
    )
    total = cur.fetchone()[0]
    cur.close()
    conn.close()
    return total


# ─── Вклады ────────────────────────────────────────────────────


def add_deposit(user_id: int, bank: str, amount: float, rate: float,
                months: int, cap: bool, daily_income: float,
                monthly_income: float, total_interest: float) -> int:
    """Добавить вклад. Возвращает id."""
    conn = get_connection()
    cur = conn.cursor()
    cap_val = cap if USE_POSTGRES else int(cap)
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO deposits (user_id, bank, amount, rate, months, cap, daily_income, monthly_income, total_interest) "
            f"VALUES ({_ph(9)}) RETURNING id",
            (user_id, bank, amount, rate, months, cap_val, daily_income, monthly_income, total_interest),
        )
        did = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO deposits (user_id, bank, amount, rate, months, cap, daily_income, monthly_income, total_interest) "
            f"VALUES ({_ph(9)})",
            (user_id, bank, amount, rate, months, cap_val, daily_income, monthly_income, total_interest),
        )
        did = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return did


def get_deposits(user_id: int) -> list[dict]:
    """Получить все вклады пользователя."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM deposits WHERE user_id = {_ph()} ORDER BY created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def delete_deposit(user_id: int, deposit_id: int) -> bool:
    """Удалить вклад."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM deposits WHERE id = {_ph()} AND user_id = {_ph()}",
        (deposit_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


# ─── Кошельки ──────────────────────────────────────────────────


def get_wallets(user_id: int) -> list[dict]:
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM wallets WHERE user_id = {_ph()} ORDER BY created_at",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def add_wallet(user_id: int, name: str, wallet_type: str = "card",
               balance: float = 0, currency: str = "RUB") -> int:
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO wallets (user_id, name, wallet_type, balance, currency) "
            f"VALUES ({_ph(5)}) RETURNING id",
            (user_id, name, wallet_type, balance, currency),
        )
        wid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO wallets (user_id, name, wallet_type, balance, currency) "
            f"VALUES ({_ph(5)})",
            (user_id, name, wallet_type, balance, currency),
        )
        wid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return wid


def delete_wallet(user_id: int, wallet_id: int) -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM wallets WHERE id = {_ph()} AND user_id = {_ph()}",
        (wallet_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


def create_transfer(user_id: int, from_wallet_id: int, to_wallet_id: int,
                    amount: float, notes: str = "") -> int:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"UPDATE wallets SET balance = balance - {_ph()} WHERE id = {_ph()} AND user_id = {_ph()}",
        (amount, from_wallet_id, user_id),
    )
    cur.execute(
        f"UPDATE wallets SET balance = balance + {_ph()} WHERE id = {_ph()} AND user_id = {_ph()}",
        (amount, to_wallet_id, user_id),
    )
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO transfers (user_id, from_wallet_id, to_wallet_id, amount, notes) "
            f"VALUES ({_ph(5)}) RETURNING id",
            (user_id, from_wallet_id, to_wallet_id, amount, notes),
        )
        tid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO transfers (user_id, from_wallet_id, to_wallet_id, amount, notes) "
            f"VALUES ({_ph(5)})",
            (user_id, from_wallet_id, to_wallet_id, amount, notes),
        )
        tid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return tid


def get_transfers(user_id: int, limit: int = 50) -> list[dict]:
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT t.*, wf.name as from_name, wt.name as to_name "
        f"FROM transfers t "
        f"LEFT JOIN wallets wf ON t.from_wallet_id = wf.id "
        f"LEFT JOIN wallets wt ON t.to_wallet_id = wt.id "
        f"WHERE t.user_id = {_ph()} ORDER BY t.created_at DESC LIMIT {_ph()}",
        (user_id, limit),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


# ─── Шаблоны ───────────────────────────────────────────────────


def get_templates(user_id: int) -> list[dict]:
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM templates WHERE user_id = {_ph()} ORDER BY created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def add_template(user_id: int, description: str, amount: float,
                 category: str, is_income: bool = False) -> int:
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO templates (user_id, description, amount, category, is_income) "
            f"VALUES ({_ph(5)}) RETURNING id",
            (user_id, description, amount, category, is_income),
        )
        tid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO templates (user_id, description, amount, category, is_income) "
            f"VALUES ({_ph(5)})",
            (user_id, description, amount, category, int(is_income)),
        )
        tid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return tid


def delete_template(user_id: int, template_id: int) -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM templates WHERE id = {_ph()} AND user_id = {_ph()}",
        (template_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


# ─── PIN-код ───────────────────────────────────────────────────


def set_pin(user_id: int, pin_hash: str):
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO pins (user_id, pin_hash) VALUES ({_ph(2)}) "
            f"ON CONFLICT (user_id) DO UPDATE SET pin_hash = EXCLUDED.pin_hash",
            (user_id, pin_hash),
        )
    else:
        cur.execute(
            f"INSERT OR REPLACE INTO pins (user_id, pin_hash) VALUES ({_ph(2)})",
            (user_id, pin_hash),
        )
    conn.commit()
    cur.close()
    conn.close()


def get_pin(user_id: int) -> str | None:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"SELECT pin_hash FROM pins WHERE user_id = {_ph()}",
        (user_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if row:
        return row[0] if isinstance(row, tuple) else row["pin_hash"]
    return None


def delete_pin(user_id: int) -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"DELETE FROM pins WHERE user_id = {_ph()}", (user_id,))
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


# ─── Теги ──────────────────────────────────────────────────────


def get_all_tags(user_id: int) -> list[str]:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"SELECT DISTINCT tags FROM transactions WHERE user_id = {_ph()} AND tags != '' AND tags IS NOT NULL",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    all_tags = set()
    for r in rows:
        val = r[0] if isinstance(r, tuple) else r["tags"]
        for tag in val.split(","):
            tag = tag.strip()
            if tag:
                all_tags.add(tag)
    return sorted(all_tags)


def update_transaction_tags(user_id: int, tx_id: int, tags: str) -> bool:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"UPDATE transactions SET tags = {_ph()} WHERE id = {_ph()} AND user_id = {_ph()}",
        (tags, tx_id, user_id),
    )
    ok = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return ok


# ─── Автосписание подписок ─────────────────────────────────────


def process_due_subscriptions() -> list[dict]:
    """Найти просроченные подписки, создать транзакции, обновить дату."""
    from datetime import timedelta
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")
    cur.execute(
        f"SELECT * FROM subscriptions WHERE next_payment <= {_ph()}", (today,),
    )
    due = [dict(r) for r in cur.fetchall()]
    processed = []
    for sub in due:
        uid = sub["user_id"]
        desc = f"Подписка: {sub['name']}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            f"INSERT INTO transactions (user_id, created_at, raw_description, amount, category, notes, tags) "
            f"VALUES ({_ph(7)})",
            (uid, now_str, desc, sub["amount"], "Подписки", f"Авто: {sub['name']}", ""),
        )
        freq = sub["frequency"]
        days = {"monthly": 30, "yearly": 365, "weekly": 7}.get(freq, 30)
        next_dt = datetime.strptime(str(sub["next_payment"])[:10], "%Y-%m-%d") + timedelta(days=days)
        cur.execute(
            f"UPDATE subscriptions SET next_payment = {_ph()} WHERE id = {_ph()}",
            (next_dt.strftime("%Y-%m-%d"), sub["id"]),
        )
        processed.append(sub)
    conn.commit()
    cur.close()
    conn.close()
    return processed


# ─── Алерты ────────────────────────────────────────────────────


def add_alert(user_id: int, rule_type: str, threshold: float,
              category: str = None, period: str = "month") -> int:
    """Создать правило алерта. Возвращает id."""
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO alerts (user_id, rule_type, category, threshold, period) "
            f"VALUES ({_ph(5)}) RETURNING id",
            (user_id, rule_type, category, threshold, period),
        )
        aid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO alerts (user_id, rule_type, category, threshold, period) "
            f"VALUES ({_ph(5)})",
            (user_id, rule_type, category, threshold, period),
        )
        aid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return aid


def get_alerts(user_id: int) -> list[dict]:
    """Получить все алерты пользователя."""
    conn = get_connection()
    if USE_POSTGRES:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM alerts WHERE user_id = {_ph()} ORDER BY created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def delete_alert(user_id: int, alert_id: int) -> bool:
    """Удалить алерт."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM alerts WHERE id = {_ph()} AND user_id = {_ph()}",
        (alert_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted


# ─── Streaks ──────────────────────────────────────────────


def get_streaks(user_id: int) -> dict:
    """Подсчитать текущий и максимальный стрик записи расходов."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"SELECT DISTINCT DATE(created_at) as d FROM transactions "
        f"WHERE user_id = {_ph()} AND amount > 0 ORDER BY d",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if not rows:
        return {"current_streak": 0, "longest_streak": 0}

    from datetime import date as dt_date, timedelta
    date_set = set()
    for r in rows:
        d = r[0] if isinstance(r, tuple) else r["d"]
        if isinstance(d, str):
            date_set.add(dt_date.fromisoformat(d))
        else:
            date_set.add(d)

    today = dt_date.today()
    current = 0
    check = today
    while check in date_set:
        current += 1
        check -= timedelta(days=1)

    sorted_dates = sorted(date_set)
    longest = 1
    run = 1
    for i in range(1, len(sorted_dates)):
        if (sorted_dates[i] - sorted_dates[i - 1]).days == 1:
            run += 1
            longest = max(longest, run)
        else:
            run = 1

    return {"current_streak": current, "longest_streak": longest}


# ─── Shopping ─────────────────────────────────────────────


def get_shopping_items(user_id: int) -> list[dict]:
    conn = get_connection()
    if USE_POSTGRES:
        import psycopg2.extras
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM shopping_items WHERE user_id = {_ph()} ORDER BY checked ASC, created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def add_shopping_item(user_id: int, name: str, price: float = 0) -> int:
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO shopping_items (user_id, name, price) VALUES ({_ph(3)}) RETURNING id",
            (user_id, name, price),
        )
        sid = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO shopping_items (user_id, name, price) VALUES ({_ph(3)})",
            (user_id, name, price),
        )
        sid = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return sid


def toggle_shopping_item(user_id: int, item_id: int):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"UPDATE shopping_items SET checked = CASE WHEN checked = 0 THEN 1 ELSE 0 END "
        f"WHERE id = {_ph()} AND user_id = {_ph()}",
        (item_id, user_id),
    )
    conn.commit()
    cur.close()
    conn.close()


def delete_shopping_item(user_id: int, item_id: int):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"DELETE FROM shopping_items WHERE id = {_ph()} AND user_id = {_ph()}",
        (item_id, user_id),
    )
    conn.commit()
    cur.close()
    conn.close()


# ─── Debts ────────────────────────────────────────────────


def get_debts(user_id: int) -> list[dict]:
    conn = get_connection()
    if USE_POSTGRES:
        import psycopg2.extras
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM debts WHERE user_id = {_ph()} ORDER BY is_paid ASC, created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def add_debt(user_id: int, person: str, amount: float, direction: str = "owe", note: str = "") -> int:
    conn = get_connection()
    cur = conn.cursor()
    if USE_POSTGRES:
        cur.execute(
            f"INSERT INTO debts (user_id, person, amount, direction, note) VALUES ({_ph(5)}) RETURNING id",
            (user_id, person, amount, direction, note),
        )
        did = cur.fetchone()[0]
    else:
        cur.execute(
            f"INSERT INTO debts (user_id, person, amount, direction, note) VALUES ({_ph(5)})",
            (user_id, person, amount, direction, note),
        )
        did = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return did


def pay_debt(user_id: int, debt_id: int):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        f"UPDATE debts SET is_paid = 1 WHERE id = {_ph()} AND user_id = {_ph()}",
        (debt_id, user_id),
    )
    conn.commit()
    cur.close()
    conn.close()
