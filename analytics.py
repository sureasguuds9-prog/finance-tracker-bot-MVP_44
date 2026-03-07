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


def get_month_comparison(user_id: int = 0) -> dict:
    """Сравнение текущего и прошлого месяца."""
    now = datetime.now()

    # Текущий месяц
    cur_start = now.replace(day=1).strftime("%Y-%m-%d")
    cur_end = now.strftime("%Y-%m-%d")
    cur_txns = get_transactions_by_period(cur_start, cur_end, user_id)
    cur_total = sum(t["amount"] for t in cur_txns)

    # Прошлый месяц
    first_of_month = now.replace(day=1)
    prev_end = (first_of_month - timedelta(days=1))
    prev_start = prev_end.replace(day=1).strftime("%Y-%m-%d")
    prev_end_str = prev_end.strftime("%Y-%m-%d")
    prev_txns = get_transactions_by_period(prev_start, prev_end_str, user_id)
    prev_total = sum(t["amount"] for t in prev_txns)

    # По категориям
    cur_by_cat = {}
    for t in cur_txns:
        cur_by_cat[t["category"]] = cur_by_cat.get(t["category"], 0) + t["amount"]
    prev_by_cat = {}
    for t in prev_txns:
        prev_by_cat[t["category"]] = prev_by_cat.get(t["category"], 0) + t["amount"]

    all_cats = sorted(set(list(cur_by_cat.keys()) + list(prev_by_cat.keys())))
    comparison = []
    for cat in all_cats:
        c = cur_by_cat.get(cat, 0)
        p = prev_by_cat.get(cat, 0)
        diff = c - p
        comparison.append({"category": cat, "current": c, "previous": p, "diff": diff})

    diff_total = cur_total - prev_total
    if prev_total > 0:
        diff_pct = (diff_total / prev_total) * 100
    else:
        diff_pct = 0

    return {
        "current_total": cur_total,
        "previous_total": prev_total,
        "diff": diff_total,
        "diff_pct": diff_pct,
        "current_count": len(cur_txns),
        "previous_count": len(prev_txns),
        "by_category": comparison,
    }
