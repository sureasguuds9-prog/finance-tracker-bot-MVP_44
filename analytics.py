"""Модуль аналитики: отчёты и статистика по расходам."""

from datetime import datetime, timedelta

import pandas as pd

from database import get_all_transactions, get_transactions_by_period


def _transactions_to_df(transactions: list[dict]) -> pd.DataFrame:
    """Конвертировать список транзакций в DataFrame."""
    if not transactions:
        return pd.DataFrame(columns=["id", "user_id", "created_at", "raw_description", "amount", "category", "notes"])
    df = pd.DataFrame(transactions)
    df["created_at"] = pd.to_datetime(df["created_at"])
    return df


def get_total_expenses(transactions: list[dict] | None = None, user_id: int = 0) -> float:
    """Общая сумма расходов."""
    if transactions is None:
        transactions = get_all_transactions(user_id)
    return sum(t["amount"] for t in transactions)


def get_expenses_by_category(transactions: list[dict] | None = None, user_id: int = 0) -> list[dict]:
    """Распределение расходов по категориям."""
    if transactions is None:
        transactions = get_all_transactions(user_id)
    df = _transactions_to_df(transactions)
    if df.empty:
        return []

    grouped = (
        df.groupby("category")["amount"]
        .agg(["sum", "count"])
        .reset_index()
        .rename(columns={"sum": "total", "count": "operations"})
        .sort_values("total", ascending=False)
    )
    total = grouped["total"].sum()
    grouped["percent"] = (grouped["total"] / total * 100).round(1)

    return grouped.to_dict("records")


def get_summary_this_month(user_id: int = 0) -> dict:
    """Сводка за текущий месяц."""
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    transactions = get_transactions_by_period(start, end, user_id)

    return {
        "period": f"{now.strftime('%B %Y')}",
        "start": start,
        "end": end,
        "total": get_total_expenses(transactions),
        "count": len(transactions),
        "by_category": get_expenses_by_category(transactions),
    }


def get_summary_last_n_days(n: int = 7, user_id: int = 0) -> dict:
    """Сводка за последние N дней."""
    now = datetime.now()
    start = (now - timedelta(days=n)).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    transactions = get_transactions_by_period(start, end, user_id)

    return {
        "period": f"Последние {n} дней",
        "start": start,
        "end": end,
        "total": get_total_expenses(transactions),
        "count": len(transactions),
        "by_category": get_expenses_by_category(transactions),
    }


def get_top_expenses(limit: int = 5, user_id: int = 0) -> list[dict]:
    """Топ самых крупных трат."""
    transactions = get_all_transactions(user_id)
    df = _transactions_to_df(transactions)
    if df.empty:
        return []
    return df.nlargest(limit, "amount")[["created_at", "raw_description", "amount", "category"]].to_dict("records")
