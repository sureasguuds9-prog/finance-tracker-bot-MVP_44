"""Web-сервер (aiohttp) для Telegram Mini App — REST API."""

import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path

from aiohttp import web

from web_auth import validate_init_data
from database import (
    get_all_transactions,
    get_transactions_by_period,
    get_budgets,
)
from analytics import (
    get_summary_this_month,
    get_summary_last_n_days,
    get_top_expenses,
    get_month_comparison,
)

STATIC_DIR = Path(__file__).parent / "static"


def _json_serial(obj):
    """Сериализация datetime для JSON."""
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")


def _json_response(data, status=200):
    return web.Response(
        text=json.dumps(data, default=_json_serial, ensure_ascii=False),
        content_type="application/json",
        status=status,
    )


# ─── Middleware: авторизация ────────────────────────────────


@web.middleware
async def auth_middleware(request, handler):
    """Проверять initData для всех /api/* запросов."""
    if request.path.startswith("/api/"):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("tma "):
            return _json_response({"error": "Unauthorized"}, 401)

        init_data = auth[4:]
        bot_token = request.app["bot_token"]
        user = await asyncio.to_thread(validate_init_data, init_data, bot_token)
        if not user:
            return _json_response({"error": "Invalid initData"}, 401)

        request["user_id"] = user.get("id", 0)

    return await handler(request)


# ─── API handlers ──────────────────────────────────────────


async def handle_index(request):
    """Отдать static/index.html."""
    html_path = STATIC_DIR / "index.html"
    if not html_path.exists():
        return web.Response(text="Dashboard not found", status=404)
    return web.FileResponse(html_path)


async def handle_summary_month(request):
    uid = request["user_id"]
    data = await asyncio.to_thread(get_summary_this_month, uid)
    return _json_response(data)


async def handle_summary_week(request):
    uid = request["user_id"]
    data = await asyncio.to_thread(get_summary_last_n_days, 7, uid)
    return _json_response(data)


async def handle_transactions(request):
    uid = request["user_id"]
    txns = await asyncio.to_thread(get_all_transactions, uid)
    # Последние 50
    return _json_response(txns[:50])


async def handle_budgets(request):
    uid = request["user_id"]
    budgets = await asyncio.to_thread(get_budgets, uid)

    # Текущие траты по категориям за месяц
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    txns = await asyncio.to_thread(get_transactions_by_period, start, end, uid)
    spent_by_cat = {}
    for t in txns:
        if t["amount"] > 0:
            spent_by_cat[t["category"]] = spent_by_cat.get(t["category"], 0) + t["amount"]

    result = []
    for b in budgets:
        cat = b["category"]
        limit_val = b["monthly_limit"]
        spent = spent_by_cat.get(cat, 0)
        pct = (spent / limit_val * 100) if limit_val > 0 else 0
        result.append({
            "category": cat,
            "monthly_limit": limit_val,
            "spent": spent,
            "percent": round(pct, 1),
        })

    return _json_response(result)


async def handle_compare(request):
    uid = request["user_id"]
    data = await asyncio.to_thread(get_month_comparison, uid)
    return _json_response(data)


async def handle_top(request):
    uid = request["user_id"]
    data = await asyncio.to_thread(get_top_expenses, 10, uid)
    return _json_response(data)


async def handle_balance(request):
    uid = request["user_id"]
    txns = await asyncio.to_thread(get_all_transactions, uid)

    income = sum(abs(t["amount"]) for t in txns if t["amount"] < 0)
    expenses = sum(t["amount"] for t in txns if t["amount"] > 0)
    balance = income - expenses

    # За текущий месяц
    now = datetime.now()
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    month_txns = await asyncio.to_thread(get_transactions_by_period, start, end, uid)
    month_income = sum(abs(t["amount"]) for t in month_txns if t["amount"] < 0)
    month_expenses = sum(t["amount"] for t in month_txns if t["amount"] > 0)
    month_balance = month_income - month_expenses

    return _json_response({
        "income": income,
        "expenses": expenses,
        "balance": balance,
        "month_income": month_income,
        "month_expenses": month_expenses,
        "month_balance": month_balance,
    })


# ─── App factory ──────────────────────────────────────────


def create_app(bot_token: str) -> web.Application:
    """Создать aiohttp-приложение."""
    app = web.Application(middlewares=[auth_middleware])
    app["bot_token"] = bot_token

    # Роуты
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/summary/month", handle_summary_month)
    app.router.add_get("/api/summary/week", handle_summary_week)
    app.router.add_get("/api/transactions", handle_transactions)
    app.router.add_get("/api/budgets", handle_budgets)
    app.router.add_get("/api/compare", handle_compare)
    app.router.add_get("/api/top", handle_top)
    app.router.add_get("/api/balance", handle_balance)

    return app


async def start_web_server(bot_token: str, port: int = 8080):
    """Запустить web-сервер (не блокирует event loop)."""
    app = create_app(bot_token)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info(f"Web-сервер запущен на порту {port}")
    return runner
