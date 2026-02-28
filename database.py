"""Модуль для работы с базой данных SQLite."""

import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "finance.db"


def get_connection() -> sqlite3.Connection:
    """Создать подключение к базе данных."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Инициализировать базу данных — создать таблицы, если их нет."""
    conn = get_connection()
    conn.execute("""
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
    cursor = conn.execute("PRAGMA table_info(transactions)")
    columns = [row["name"] for row in cursor.fetchall()]
    if "user_id" not in columns:
        conn.execute("ALTER TABLE transactions ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_transactions_user_id
        ON transactions(user_id)
    """)
    conn.commit()
    conn.close()


def add_transaction(raw_description: str, amount: float, category: str, notes: str = "", user_id: int = 0) -> int:
    """Добавить транзакцию в базу данных. Возвращает id записи."""
    conn = get_connection()
    cursor = conn.execute(
        "INSERT INTO transactions (user_id, created_at, raw_description, amount, category, notes) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, datetime.now().isoformat(), raw_description, amount, category, notes),
    )
    conn.commit()
    tx_id = cursor.lastrowid
    conn.close()
    return tx_id


def get_all_transactions(user_id: int = 0) -> list[dict]:
    """Получить все транзакции конкретного пользователя."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transactions WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_transactions_by_period(start_date: str, end_date: str, user_id: int = 0) -> list[dict]:
    """Получить транзакции за период (формат дат: YYYY-MM-DD)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transactions WHERE user_id = ? AND date(created_at) BETWEEN ? AND ? ORDER BY created_at DESC",
        (user_id, start_date, end_date),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_transactions_by_category(category: str, user_id: int = 0) -> list[dict]:
    """Получить транзакции по категории."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM transactions WHERE user_id = ? AND category = ? ORDER BY created_at DESC",
        (user_id, category),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_transaction(tx_id: int, user_id: int = 0) -> bool:
    """Удалить транзакцию по id (только свою). Возвращает True если запись была удалена."""
    conn = get_connection()
    cursor = conn.execute(
        "DELETE FROM transactions WHERE id = ? AND user_id = ?",
        (tx_id, user_id),
    )
    conn.commit()
    deleted = cursor.rowcount > 0
    conn.close()
    return deleted
