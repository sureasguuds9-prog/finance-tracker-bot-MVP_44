"""Модуль для работы с базой данных PostgreSQL."""

import os
import psycopg2
import psycopg2.extras
from datetime import datetime


DATABASE_URL = os.getenv("DATABASE_URL", "")


def get_connection():
    """Создать подключение к базе данных."""
    conn = psycopg2.connect(DATABASE_URL)
    return conn


def init_db():
    """Инициализировать базу данных — создать таблицы, если их нет."""
    conn = get_connection()
    cur = conn.cursor()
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
    conn.commit()
    cur.close()
    conn.close()


def add_transaction(raw_description: str, amount: float, category: str, notes: str = "", user_id: int = 0) -> int:
    """Добавить транзакцию в базу данных. Возвращает id записи."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO transactions (user_id, created_at, raw_description, amount, category, notes) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (user_id, datetime.now(), raw_description, amount, category, notes),
    )
    tx_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return tx_id


def get_all_transactions(user_id: int = 0) -> list[dict]:
    """Получить все транзакции конкретного пользователя."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM transactions WHERE user_id = %s ORDER BY created_at DESC",
        (user_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def get_transactions_by_period(start_date: str, end_date: str, user_id: int = 0) -> list[dict]:
    """Получить транзакции за период (формат дат: YYYY-MM-DD)."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM transactions WHERE user_id = %s AND created_at::date BETWEEN %s AND %s ORDER BY created_at DESC",
        (user_id, start_date, end_date),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def get_transactions_by_category(category: str, user_id: int = 0) -> list[dict]:
    """Получить транзакции по категории."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM transactions WHERE user_id = %s AND category = %s ORDER BY created_at DESC",
        (user_id, category),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [dict(r) for r in rows]


def delete_transaction(tx_id: int, user_id: int = 0) -> bool:
    """Удалить транзакцию по id (только свою). Возвращает True если запись была удалена."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "DELETE FROM transactions WHERE id = %s AND user_id = %s",
        (tx_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return deleted
