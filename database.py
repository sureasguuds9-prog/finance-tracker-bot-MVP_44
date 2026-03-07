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

    conn.commit()
    cur.close()
    conn.close()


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
