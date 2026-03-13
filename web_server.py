"""Web-сервер (aiohttp) для Telegram Mini App — REST API."""

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, date
from pathlib import Path

import aiohttp as client_aiohttp
from aiohttp import web

from web_auth import validate_init_data
from database import (
    get_all_transactions,
    get_transactions_by_period,
    get_transactions_by_category,
    get_budgets,
    get_goals,
    get_subscriptions,
    renew_subscription,
    get_daily_totals,
    get_transactions_for_date,
    get_active_challenges,
    get_completed_challenges,
    get_achievements,
    get_total_points,
    add_transaction,
    update_transaction,
    delete_transaction,
    add_subscription,
    create_challenge,
    add_goal,
    add_to_goal,
    set_budget,
    delete_subscription,
    delete_budget,
    delete_goal,
    get_deposits,
    add_deposit,
    delete_deposit,
    search_transactions,
    get_alerts,
    add_alert,
    delete_alert,
    get_wallets,
    add_wallet,
    delete_wallet,
    create_transfer,
    get_transfers,
    get_templates,
    add_template,
    delete_template,
    get_pin,
    set_pin,
    delete_pin,
    get_all_tags,
    update_transaction_tags,
    process_due_subscriptions,
)
from analytics import (
    get_summary_this_month,
    get_summary_last_n_days,
    get_top_expenses,
    get_month_comparison,
)

STATIC_DIR = Path(__file__).parent / "static"


def _json_serial(obj):
    """Сериализация datetime/date для JSON."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Type {type(obj)} not serializable")


CBR_URL = "https://www.cbr-xml-daily.ru/daily_json.js"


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
        # Для GET-загрузок (CSV) — поддержка auth через query-параметр
        if not auth.startswith("tma "):
            qa = request.query.get("_auth", "")
            if qa:
                auth = "tma " + qa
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
    """Отдать static/index.html (без кэширования)."""
    html_path = STATIC_DIR / "index.html"
    if not html_path.exists():
        return web.Response(text="Dashboard not found", status=404)
    content = html_path.read_text("utf-8")
    return web.Response(
        text=content,
        content_type="text/html",
        charset="utf-8",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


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


# ─── Analytics (день/неделя/месяц) ─────────────────────


async def handle_analytics(request):
    """Аналитика по периоду: ?period=day|week|month."""
    uid = request["user_id"]
    period = request.query.get("period", "month")
    now = datetime.now()

    if period == "day":
        start = now.strftime("%Y-%m-%d")
        end = start
        label = "Сегодня"
    elif period == "week":
        start = (now - timedelta(days=6)).strftime("%Y-%m-%d")
        end = now.strftime("%Y-%m-%d")
        label = "Последние 7 дней"
    else:
        start = now.replace(day=1).strftime("%Y-%m-%d")
        end = now.strftime("%Y-%m-%d")
        label = now.strftime("%B %Y")

    txns = await asyncio.to_thread(get_transactions_by_period, start, end, uid)

    expenses = [t for t in txns if t["amount"] > 0]
    incomes = [t for t in txns if t["amount"] < 0]
    total_exp = sum(t["amount"] for t in expenses)
    total_inc = sum(abs(t["amount"]) for t in incomes)

    # По категориям
    by_cat = {}
    by_cat_count = {}
    for t in expenses:
        cat = t["category"]
        by_cat[cat] = by_cat.get(cat, 0) + t["amount"]
        by_cat_count[cat] = by_cat_count.get(cat, 0) + 1
    categories = []
    for cat, total in sorted(by_cat.items(), key=lambda x: -x[1]):
        pct = round(total / total_exp * 100, 1) if total_exp > 0 else 0
        categories.append({"category": cat, "total": round(total, 0), "percent": pct, "count": by_cat_count.get(cat, 0)})

    # Топ расходов
    top = sorted(expenses, key=lambda t: -t["amount"])[:5]

    return _json_response({
        "period": period,
        "label": label,
        "total_expenses": round(total_exp, 0),
        "total_income": round(total_inc, 0),
        "balance": round(total_inc - total_exp, 0),
        "tx_count": len(expenses),
        "by_category": categories,
        "top_expenses": [{"desc": t["raw_description"][:40], "amount": t["amount"], "category": t["category"]} for t in top],
    })


# ─── Goals ──────────────────────────────────────────────


async def handle_goals(request):
    uid = request["user_id"]
    goals = await asyncio.to_thread(get_goals, uid)
    result = []
    now = datetime.now()
    for g in goals:
        target = g["target_amount"]
        saved = g["saved_amount"]
        pct = (saved / target * 100) if target > 0 else 0
        remaining = max(0, target - saved)

        # Прогноз
        created = g.get("created_at")
        forecast = None
        if saved > 0 and created:
            if isinstance(created, str):
                try:
                    created = datetime.fromisoformat(created)
                except (ValueError, TypeError):
                    created = None
            if created:
                days_elapsed = max(1, (now - created).days)
                rate = saved / days_elapsed
                if rate > 0:
                    days_left = remaining / rate
                    forecast = (now + timedelta(days=days_left)).strftime("%Y-%m-%d")

        result.append({
            "id": g["id"], "name": g["name"],
            "target_amount": target, "saved_amount": saved,
            "percent": round(pct, 1), "remaining": remaining,
            "deadline": str(g["deadline"]) if g.get("deadline") else None,
            "forecast": forecast,
        })
    return _json_response(result)


# ─── Subscriptions ─────────────────────────────────────────


async def handle_subscriptions(request):
    uid = request["user_id"]
    subs = await asyncio.to_thread(get_subscriptions, uid)
    now = datetime.now().date()
    result = []
    total_monthly = 0
    for s in subs:
        freq = s["frequency"]
        amt = s["amount"]
        monthly = amt
        if freq == "yearly":
            monthly = amt / 12
        elif freq == "weekly":
            monthly = amt * 4.33

        np = s["next_payment"]
        if isinstance(np, str):
            try:
                np = datetime.strptime(np, "%Y-%m-%d").date()
            except (ValueError, TypeError):
                np = now
        days_until = (np - now).days

        total_monthly += monthly
        result.append({
            "id": s["id"], "name": s["name"],
            "amount": amt, "frequency": freq,
            "monthly_cost": round(monthly, 0),
            "next_payment": str(np),
            "days_until": days_until,
        })

    return _json_response({
        "subscriptions": result,
        "total_monthly": round(total_monthly, 0),
    })


# ─── Subscription renew ───────────────────────────────────


async def handle_subscription_renew(request):
    """Продлить подписку: POST /api/subscriptions/renew {id, next_payment}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    sub_id = body.get("id")
    new_date = body.get("next_payment")
    if not sub_id or not new_date:
        return _json_response({"error": "id and next_payment required"}, 400)

    ok = await asyncio.to_thread(renew_subscription, uid, int(sub_id), new_date)
    if not ok:
        return _json_response({"error": "subscription not found"}, 404)
    return _json_response({"ok": True, "next_payment": new_date})


# ─── Calendar ──────────────────────────────────────────────


async def handle_calendar(request):
    uid = request["user_id"]
    daily = await asyncio.to_thread(get_daily_totals, uid, 365)
    return _json_response(daily)


async def handle_calendar_day(request):
    uid = request["user_id"]
    date_str = request.query.get("date", "")
    if not date_str:
        return _json_response({"error": "date required"}, 400)
    txns = await asyncio.to_thread(get_transactions_for_date, uid, date_str)
    return _json_response(txns)


# ─── Challenges ────────────────────────────────────────────


async def handle_challenges(request):
    uid = request["user_id"]
    active = await asyncio.to_thread(get_active_challenges, uid)
    completed = await asyncio.to_thread(get_completed_challenges, uid)
    achievements = await asyncio.to_thread(get_achievements, uid)
    total_points = await asyncio.to_thread(get_total_points, uid)

    active_result = []
    now = datetime.now()
    for ch in active:
        started = ch["started_at"]
        if isinstance(started, str):
            try:
                started = datetime.fromisoformat(started)
            except (ValueError, TypeError):
                started = now
        end_date = started + timedelta(days=ch["duration_days"])
        days_left = max(0, (end_date - now).days)

        start_str = started.strftime("%Y-%m-%d")
        end_str = min(now, end_date).strftime("%Y-%m-%d")
        txns = await asyncio.to_thread(get_transactions_by_period, start_str, end_str, uid)
        expenses = [t for t in txns if t["amount"] > 0]

        ch_type = ch["type"]
        target = ch["target_value"]
        progress_pct = 0
        detail = ""

        if ch_type == "daily_limit":
            from collections import defaultdict
            daily = defaultdict(float)
            for t in expenses:
                day = str(t["created_at"])[:10]
                daily[day] += t["amount"]
            max_daily = max(daily.values()) if daily else 0
            progress_pct = min(100, (1 - max_daily / target) * 100) if target > 0 else 100
            detail = f"Макс./день: {max_daily:.0f}/{target:.0f} руб."

        elif ch_type == "no_category":
            cat = ch.get("category", "")
            cat_count = sum(1 for t in expenses if t.get("category") == cat)
            progress_pct = 100 if cat_count == 0 else 0
            detail = f"Трат в «{cat}»: {cat_count}"

        elif ch_type == "total_limit":
            total = sum(t["amount"] for t in expenses)
            progress_pct = min(100, (1 - total / target) * 100) if target > 0 else 100
            detail = f"Потрачено: {total:.0f}/{target:.0f} руб."

        active_result.append({
            **ch, "days_left": days_left,
            "progress_pct": round(max(0, progress_pct), 1),
            "detail": detail,
        })

    return _json_response({
        "active": active_result,
        "completed": [dict(c) for c in completed],
        "achievements": [dict(a) for a in achievements],
        "total_points": total_points,
    })


# ─── Currency ──────────────────────────────────────────────


async def _get_rates(app):
    """Получить курсы ЦБ с кешированием на 1 час."""
    cache = app.get("cbr_cache", {})
    now = datetime.now()
    if cache.get("updated_at") and (now - cache["updated_at"]).total_seconds() < 3600:
        return cache["rates"]

    try:
        async with client_aiohttp.ClientSession() as session:
            async with session.get(CBR_URL, timeout=client_aiohttp.ClientTimeout(total=5)) as resp:
                data = await resp.json(content_type=None)

        rates = {}
        for code, info in data.get("Valute", {}).items():
            rates[code] = {
                "name": info["Name"],
                "value": info["Value"],
                "nominal": info["Nominal"],
                "rate": round(info["Value"] / info["Nominal"], 4),
            }
        app["cbr_cache"] = {"rates": rates, "updated_at": now}
        return rates
    except Exception as e:
        logging.warning(f"CBR API error: {e}")
        return cache.get("rates", {})


async def handle_rates(request):
    rates = await _get_rates(request.app)
    popular = {c: rates[c] for c in ["USD", "EUR", "CNY", "GBP"] if c in rates}
    return _json_response({"popular": popular, "all": rates})


async def handle_convert(request):
    rates = await _get_rates(request.app)
    try:
        amount = float(request.query.get("amount", 0))
    except (ValueError, TypeError):
        return _json_response({"error": "invalid amount"}, 400)

    from_cur = request.query.get("from", "USD").upper()
    to_cur = request.query.get("to", "RUB").upper()

    if from_cur == "RUB":
        if to_cur not in rates:
            return _json_response({"error": f"Unknown: {to_cur}"}, 400)
        result = amount / rates[to_cur]["rate"]
    elif to_cur == "RUB":
        if from_cur not in rates:
            return _json_response({"error": f"Unknown: {from_cur}"}, 400)
        result = amount * rates[from_cur]["rate"]
    else:
        if from_cur not in rates or to_cur not in rates:
            return _json_response({"error": "Unknown currency"}, 400)
        result = amount * rates[from_cur]["rate"] / rates[to_cur]["rate"]

    return _json_response({
        "amount": amount, "from": from_cur, "to": to_cur,
        "result": round(result, 2),
    })


# ─── Add transaction (POST) ──────────────────────────────


async def handle_add_transaction(request):
    """Записать расход/доход: POST /api/transactions {description, amount, category, is_income?}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    description = body.get("description", "").strip()
    amount = body.get("amount")
    category = body.get("category", "").strip()
    is_income = body.get("is_income", False)
    notes = body.get("notes", "").strip()

    if not description or not amount or not category:
        return _json_response({"error": "description, amount and category required"}, 400)

    try:
        amount = float(amount)
    except (ValueError, TypeError):
        return _json_response({"error": "invalid amount"}, 400)

    if amount == 0:
        return _json_response({"error": "amount must not be zero"}, 400)

    # Доход — отрицательная сумма
    if is_income and amount > 0:
        amount = -amount

    tx_id = await asyncio.to_thread(
        add_transaction, description, amount, category, notes, uid
    )
    return _json_response({"ok": True, "id": tx_id})


# ─── Add subscription (POST) ────────────────────────────


async def handle_add_subscription(request):
    """Создать подписку: POST /api/subscriptions {name, amount, frequency?, next_payment?}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    name = body.get("name", "").strip()
    amount = body.get("amount")

    if not name or not amount:
        return _json_response({"error": "name and amount required"}, 400)

    try:
        amount = float(amount)
    except (ValueError, TypeError):
        return _json_response({"error": "invalid amount"}, 400)

    frequency = body.get("frequency", "monthly").strip()
    next_payment = body.get("next_payment") or None

    sub_id = await asyncio.to_thread(
        add_subscription, uid, name, amount, frequency, next_payment
    )
    return _json_response({"ok": True, "id": sub_id})


# ─── Add challenge (POST) ───────────────────────────────


async def handle_add_challenge(request):
    """Создать челлендж: POST /api/challenges {type, target_value, category?, duration_days?}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    ch_type = body.get("type", "").strip()
    target_value = body.get("target_value")

    if not ch_type or not target_value:
        return _json_response({"error": "type and target_value required"}, 400)

    try:
        target_value = float(target_value)
    except (ValueError, TypeError):
        return _json_response({"error": "invalid target_value"}, 400)

    category = body.get("category") or None
    duration_days = int(body.get("duration_days", 7))

    ch_id = await asyncio.to_thread(
        create_challenge, uid, ch_type, target_value, category, duration_days
    )
    return _json_response({"ok": True, "id": ch_id})


# ─── Export CSV (GET) ────────────────────────────────────


async def handle_export_csv(request):
    """Скачать CSV: GET /api/export."""
    uid = request["user_id"]
    txns = await asyncio.to_thread(get_all_transactions, uid)

    # BOM для корректного открытия в Excel
    import io, csv
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(["Дата", "Описание", "Сумма", "Категория"])
    for t in txns:
        writer.writerow([
            t.get("created_at", ""),
            t.get("raw_description", ""),
            t.get("amount", ""),
            t.get("category", ""),
        ])

    body = buf.getvalue()
    return web.Response(
        text=body,
        content_type="text/csv",
        charset="utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="expenses.csv"',
        },
    )


# ─── Add goal (POST) ─────────────────────────────────────


async def handle_add_goal(request):
    """Создать цель: POST /api/goals {name, target_amount, deadline?}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    name = body.get("name", "").strip()
    target_amount = body.get("target_amount")

    if not name or not target_amount:
        return _json_response({"error": "name and target_amount required"}, 400)

    try:
        target_amount = float(target_amount)
    except (ValueError, TypeError):
        return _json_response({"error": "invalid target_amount"}, 400)

    deadline = body.get("deadline") or None
    goal_id = await asyncio.to_thread(add_goal, uid, name, target_amount, deadline)
    return _json_response({"ok": True, "id": goal_id})


# ─── Set budget (POST) ───────────────────────────────────


async def handle_set_budget(request):
    """Установить бюджет: POST /api/budgets {category, monthly_limit}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    category = body.get("category", "").strip()
    monthly_limit = body.get("monthly_limit")

    if not category or not monthly_limit:
        return _json_response({"error": "category and monthly_limit required"}, 400)

    try:
        monthly_limit = float(monthly_limit)
    except (ValueError, TypeError):
        return _json_response({"error": "invalid monthly_limit"}, 400)

    await asyncio.to_thread(set_budget, uid, category, monthly_limit)
    return _json_response({"ok": True})


# ─── Delete subscription (POST) ──────────────────────────


async def handle_delete_subscription(request):
    """Удалить подписку: POST /api/subscriptions/delete {name}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    name = body.get("name", "").strip()
    if not name:
        return _json_response({"error": "name required"}, 400)

    ok = await asyncio.to_thread(delete_subscription, uid, name)
    if not ok:
        return _json_response({"error": "subscription not found"}, 404)
    return _json_response({"ok": True})


async def handle_delete_budget(request):
    """Удалить бюджет: POST /api/budgets/delete {category}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    category = body.get("category", "").strip()
    if not category:
        return _json_response({"error": "category required"}, 400)
    ok = await asyncio.to_thread(delete_budget, uid, category)
    if not ok:
        return _json_response({"error": "budget not found"}, 404)
    return _json_response({"ok": True})


async def handle_delete_goal(request):
    """Удалить цель: POST /api/goals/delete {name}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    name = body.get("name", "").strip()
    if not name:
        return _json_response({"error": "name required"}, 400)
    ok = await asyncio.to_thread(delete_goal, uid, name)
    if not ok:
        return _json_response({"error": "goal not found"}, 404)
    return _json_response({"ok": True})


async def handle_topup_goal(request):
    """Пополнить цель: POST /api/goals/topup {name, amount}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    name = body.get("name", "").strip()
    amount = body.get("amount")
    if not name or not amount:
        return _json_response({"error": "name and amount required"}, 400)
    try:
        amount = float(amount)
    except (ValueError, TypeError):
        return _json_response({"error": "invalid amount"}, 400)
    ok = await asyncio.to_thread(add_to_goal, uid, name, amount)
    if not ok:
        return _json_response({"error": "goal not found"}, 404)
    return _json_response({"ok": True})


async def handle_trends(request):
    """Тренд расходов по дням: GET /api/trends?days=30."""
    uid = request["user_id"]
    days = int(request.query.get("days", "30"))
    daily = await asyncio.to_thread(get_daily_totals, uid, days)
    return _json_response(daily)


async def handle_forecast(request):
    """Прогноз расходов на текущий месяц: GET /api/forecast."""
    uid = request["user_id"]
    today = date.today()
    start_of_month = today.replace(day=1).isoformat()
    end_of_today = today.isoformat()
    txns = await asyncio.to_thread(
        get_transactions_by_period, start_of_month, end_of_today, uid
    )
    total_spent = sum(t["amount"] for t in txns if t["amount"] > 0)
    days_passed = today.day
    days_in_month = 30
    if today.month in (1, 3, 5, 7, 8, 10, 12):
        days_in_month = 31
    elif today.month == 2:
        days_in_month = 29 if today.year % 4 == 0 else 28
    daily_avg = total_spent / max(days_passed, 1)
    forecast = daily_avg * days_in_month
    days_left = days_in_month - days_passed

    # Forecasts by category
    cat_totals = {}
    for t in txns:
        if t["amount"] > 0:
            cat_totals[t["category"]] = cat_totals.get(t["category"], 0) + t["amount"]
    cat_forecast = []
    for cat, spent in sorted(cat_totals.items(), key=lambda x: -x[1]):
        cat_forecast.append({
            "category": cat,
            "spent": round(spent, 2),
            "forecast": round(spent / max(days_passed, 1) * days_in_month, 2),
        })

    return _json_response({
        "total_spent": round(total_spent, 2),
        "daily_avg": round(daily_avg, 2),
        "forecast": round(forecast, 2),
        "days_passed": days_passed,
        "days_left": days_left,
        "days_in_month": days_in_month,
        "by_category": cat_forecast,
    })


async def handle_edit_transaction(request):
    """Редактировать транзакцию: POST /api/transactions/edit {id, amount?, category?, description?}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    tx_id = body.get("id")
    if not tx_id:
        return _json_response({"error": "id required"}, 400)

    kwargs = {}
    if "amount" in body:
        try:
            kwargs["amount"] = float(body["amount"])
        except (ValueError, TypeError):
            return _json_response({"error": "invalid amount"}, 400)
    if "category" in body and body["category"]:
        kwargs["category"] = body["category"].strip()
    if "description" in body and body["description"]:
        kwargs["raw_description"] = body["description"].strip()

    if not kwargs:
        return _json_response({"error": "nothing to update"}, 400)

    ok = await asyncio.to_thread(update_transaction, int(tx_id), uid, **kwargs)
    if not ok:
        return _json_response({"error": "transaction not found"}, 404)
    return _json_response({"ok": True})


async def handle_delete_transaction(request):
    """Удалить транзакцию: POST /api/transactions/delete {id}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    tx_id = body.get("id")
    if not tx_id:
        return _json_response({"error": "id required"}, 400)

    ok = await asyncio.to_thread(delete_transaction, int(tx_id), uid)
    if not ok:
        return _json_response({"error": "transaction not found"}, 404)
    return _json_response({"ok": True})


# ─── Categories (единый список) ─────────────────────────


EXPENSE_CATEGORIES = [
    "Продукты", "Еда и напитки", "Транспорт", "Развлечения",
    "Коммунальные услуги", "Здоровье", "Одежда", "Образование",
    "Подписки", "Красота и уход", "Дом и ремонт", "Дети",
    "Путешествия", "Подарки", "Домашние животные",
    "Техника и электроника", "Переводы и комиссии", "Алкоголь", "Другое",
]
INCOME_CATEGORIES = [
    "Доход", "Зарплата", "Фриланс", "Подарок", "Кэшбэк", "Инвестиции", "Другое",
]


async def handle_categories(request):
    """Список категорий: GET /api/categories."""
    return _json_response({
        "expense": EXPENSE_CATEGORIES,
        "income": INCOME_CATEGORIES,
    })


# ─── Deposits (портфель вкладов) ─────────────────────────


async def handle_deposits(request):
    """Получить вклады: GET /api/deposits."""
    uid = request["user_id"]
    deps = await asyncio.to_thread(get_deposits, uid)
    return _json_response(deps)


async def handle_add_deposit(request):
    """Добавить вклад: POST /api/deposits {bank, amount, rate, months, cap}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    bank = body.get("bank", "Вклад").strip()
    try:
        amount = float(body.get("amount", 0))
        rate = float(body.get("rate", 0))
        months = int(body.get("months", 0))
    except (ValueError, TypeError):
        return _json_response({"error": "invalid numbers"}, 400)

    if amount <= 0 or rate <= 0 or months <= 0:
        return _json_response({"error": "amount, rate, months must be > 0"}, 400)

    cap = bool(body.get("cap", False))

    # Расчёт
    if cap:
        final_amount = amount * ((1 + rate / 100 / 12) ** months)
    else:
        final_amount = amount + (amount * rate / 100 / 365 * months * 30)
    total_interest = final_amount - amount
    total_days = months * 30
    daily_income = total_interest / max(total_days, 1)
    monthly_income = total_interest / max(months, 1)

    dep_id = await asyncio.to_thread(
        add_deposit, uid, bank, amount, rate, months, cap,
        round(daily_income, 4), round(monthly_income, 2), round(total_interest, 2),
    )
    return _json_response({"ok": True, "id": dep_id})


async def handle_delete_deposit(request):
    """Удалить вклад: POST /api/deposits/delete {id}."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    dep_id = body.get("id")
    if not dep_id:
        return _json_response({"error": "id required"}, 400)
    ok = await asyncio.to_thread(delete_deposit, uid, int(dep_id))
    if not ok:
        return _json_response({"error": "deposit not found"}, 404)
    return _json_response({"ok": True})


async def handle_recommendations(request):
    """AI-рекомендации по расходам: GET /api/recommendations."""
    uid = request["user_id"]
    today = date.today()
    start = today.replace(day=1).isoformat()
    txns = await asyncio.to_thread(
        get_transactions_by_period, start, today.isoformat(), uid
    )
    budgets = await asyncio.to_thread(get_budgets, uid)
    total = sum(t["amount"] for t in txns if t["amount"] > 0)
    days_passed = max(today.day, 1)

    # Build category stats
    cat_totals = {}
    for t in txns:
        if t["amount"] > 0:
            cat_totals[t["category"]] = cat_totals.get(t["category"], 0) + t["amount"]

    tips = []
    # Tip 1: biggest category
    if cat_totals:
        top_cat = max(cat_totals, key=cat_totals.get)
        top_pct = round(cat_totals[top_cat] / max(total, 1) * 100)
        if top_pct >= 40:
            tips.append(f"🔴 {top_cat} — {top_pct}% всех расходов. Стоит обратить внимание!")
        elif top_pct >= 25:
            tips.append(f"🟡 {top_cat} — основная статья расходов ({top_pct}%)")

    # Tip 2: budget warnings
    for b in budgets:
        if b["percent"] >= 90:
            tips.append(f"⚠️ Бюджет «{b['category']}» почти исчерпан ({b['percent']:.0f}%)")
        elif b["percent"] >= 70:
            tips.append(f"📊 Бюджет «{b['category']}» использован на {b['percent']:.0f}%")

    # Tip 3: daily average
    daily_avg = total / days_passed
    if daily_avg > 0:
        tips.append(f"📈 Средний расход: {round(daily_avg)} руб./день")

    # Tip 4: small frequent expenses
    freq = {}
    for t in txns:
        if t["amount"] > 0 and t["amount"] < 500:
            cat = t["category"]
            freq[cat] = freq.get(cat, 0) + 1
    for cat, count in freq.items():
        if count >= 10:
            tips.append(f"☕ {cat}: {count} мелких покупок — вместе {round(cat_totals.get(cat, 0))} руб.")

    if not tips:
        tips.append("✅ Расходы в норме! Продолжайте в том же духе.")

    return _json_response({"tips": tips})


# ─── Search transactions ──────────────────────────────────


async def handle_search_transactions(request):
    """Поиск транзакций: GET /api/transactions/search?q=query&category=..."""
    uid = request["user_id"]
    query = request.query.get("q", "").strip()
    category = request.query.get("category", "").strip()
    if not query or len(query) < 2:
        return _json_response({"error": "query too short"}, 400)
    txns = await asyncio.to_thread(search_transactions, uid, query)
    # Filter by category if specified
    if category:
        txns = [t for t in txns if t.get("category", "") == category]
    return _json_response(txns)


# ─── Yearly report ────────────────────────────────────────


async def handle_yearly_report(request):
    """Годовой отчёт: GET /api/report/year?year=2026."""
    uid = request["user_id"]
    year = int(request.query.get("year", datetime.now().year))
    start = f"{year}-01-01"
    end = f"{year}-12-31"
    txns = await asyncio.to_thread(get_transactions_by_period, start, end, uid)

    expenses = [t for t in txns if t["amount"] > 0]
    incomes = [t for t in txns if t["amount"] < 0]
    total_exp = sum(t["amount"] for t in expenses)
    total_inc = sum(abs(t["amount"]) for t in incomes)

    # По месяцам
    monthly = {}
    for t in txns:
        m = str(t["created_at"])[:7]  # YYYY-MM
        if m not in monthly:
            monthly[m] = {"expenses": 0, "income": 0, "count": 0}
        if t["amount"] > 0:
            monthly[m]["expenses"] += t["amount"]
        else:
            monthly[m]["income"] += abs(t["amount"])
        monthly[m]["count"] += 1

    months_data = []
    for m in sorted(monthly.keys()):
        d = monthly[m]
        months_data.append({
            "month": m,
            "expenses": round(d["expenses"]),
            "income": round(d["income"]),
            "balance": round(d["income"] - d["expenses"]),
            "count": d["count"],
        })

    # По категориям (расходы)
    by_cat = {}
    for t in expenses:
        by_cat[t["category"]] = by_cat.get(t["category"], 0) + t["amount"]
    categories = []
    for cat, total in sorted(by_cat.items(), key=lambda x: -x[1]):
        pct = round(total / max(total_exp, 1) * 100, 1)
        categories.append({"category": cat, "total": round(total), "percent": pct})

    # Рекорды
    max_expense = max(expenses, key=lambda t: t["amount"]) if expenses else None
    avg_daily = (total_exp / max(1, (datetime.now() - datetime(year, 1, 1)).days)) if year == datetime.now().year else (total_exp / 365)

    # Лучший/худший месяц
    best_month = min(months_data, key=lambda m: m["expenses"]) if months_data else None
    worst_month = max(months_data, key=lambda m: m["expenses"]) if months_data else None

    return _json_response({
        "year": year,
        "total_expenses": round(total_exp),
        "total_income": round(total_inc),
        "balance": round(total_inc - total_exp),
        "tx_count": len(txns),
        "avg_monthly_expenses": round(total_exp / max(len(months_data), 1)),
        "avg_daily_expenses": round(avg_daily),
        "by_month": months_data,
        "by_category": categories,
        "max_expense": {"desc": max_expense["raw_description"][:50], "amount": max_expense["amount"], "date": str(max_expense["created_at"])[:10]} if max_expense else None,
        "best_month": best_month,
        "worst_month": worst_month,
    })


# ─── Alerts (умные оповещения) ────────────────────────────


async def handle_alerts(request):
    """Получить алерты: GET /api/alerts."""
    uid = request["user_id"]
    alerts = await asyncio.to_thread(get_alerts, uid)

    # Check each alert status
    today = date.today()
    result = []
    for a in alerts:
        rule = a["rule_type"]
        threshold = a["threshold"]
        category = a.get("category")
        period = a.get("period", "month")

        # Determine period range
        if period == "week":
            start = (today - timedelta(days=6)).isoformat()
        elif period == "day":
            start = today.isoformat()
        else:
            start = today.replace(day=1).isoformat()
        end = today.isoformat()

        txns = await asyncio.to_thread(get_transactions_by_period, start, end, uid)
        expenses = [t for t in txns if t["amount"] > 0]

        current = 0
        triggered = False

        if rule == "total_limit":
            current = sum(t["amount"] for t in expenses)
            triggered = current >= threshold
        elif rule == "category_limit" and category:
            current = sum(t["amount"] for t in expenses if t["category"] == category)
            triggered = current >= threshold
        elif rule == "single_tx":
            max_tx = max((t["amount"] for t in expenses), default=0)
            current = max_tx
            triggered = max_tx >= threshold

        result.append({
            **{k: v for k, v in a.items() if k != "created_at"},
            "created_at": str(a.get("created_at", "")),
            "current": round(current),
            "triggered": triggered,
            "percent": round(current / max(threshold, 1) * 100, 1),
        })

    return _json_response(result)


async def handle_add_alert(request):
    """Создать алерт: POST /api/alerts."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)

    rule_type = body.get("rule_type", "").strip()
    if rule_type not in ("total_limit", "category_limit", "single_tx"):
        return _json_response({"error": "invalid rule_type"}, 400)

    try:
        threshold = float(body.get("threshold", 0))
    except (ValueError, TypeError):
        return _json_response({"error": "invalid threshold"}, 400)

    if threshold <= 0:
        return _json_response({"error": "threshold must be > 0"}, 400)

    category = body.get("category") or None
    period = body.get("period", "month")
    if period not in ("day", "week", "month"):
        period = "month"

    aid = await asyncio.to_thread(add_alert, uid, rule_type, threshold, category, period)
    return _json_response({"ok": True, "id": aid})


async def handle_delete_alert(request):
    """Удалить алерт: POST /api/alerts/delete."""
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    aid = body.get("id")
    if not aid:
        return _json_response({"error": "id required"}, 400)
    ok = await asyncio.to_thread(delete_alert, uid, int(aid))
    if not ok:
        return _json_response({"error": "alert not found"}, 404)
    return _json_response({"ok": True})


# ─── Wallets ──────────────────────────────────────────────


async def handle_wallets(request):
    uid = request["user_id"]
    wallets = await asyncio.to_thread(get_wallets, uid)
    return _json_response([{**w, "created_at": str(w.get("created_at", ""))} for w in wallets])


async def handle_add_wallet(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    name = body.get("name", "").strip()
    if not name:
        return _json_response({"error": "name required"}, 400)
    wtype = body.get("wallet_type", "card")
    balance = float(body.get("balance", 0))
    currency = body.get("currency", "RUB")
    wid = await asyncio.to_thread(add_wallet, uid, name, wtype, balance, currency)
    return _json_response({"ok": True, "id": wid})


async def handle_delete_wallet(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    wid = body.get("id")
    if not wid:
        return _json_response({"error": "id required"}, 400)
    ok = await asyncio.to_thread(delete_wallet, uid, int(wid))
    return _json_response({"ok": ok})


async def handle_transfers(request):
    uid = request["user_id"]
    transfers = await asyncio.to_thread(get_transfers, uid)
    return _json_response([{**t, "created_at": str(t.get("created_at", ""))} for t in transfers])


async def handle_create_transfer(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    from_id = body.get("from_wallet_id")
    to_id = body.get("to_wallet_id")
    amount = body.get("amount")
    if not all([from_id, to_id, amount]):
        return _json_response({"error": "from_wallet_id, to_wallet_id, amount required"}, 400)
    notes = body.get("notes", "")
    tid = await asyncio.to_thread(create_transfer, uid, int(from_id), int(to_id), float(amount), notes)
    return _json_response({"ok": True, "id": tid})


# ─── Templates ────────────────────────────────────────────


async def handle_templates(request):
    uid = request["user_id"]
    templates = await asyncio.to_thread(get_templates, uid)
    return _json_response([{**t, "created_at": str(t.get("created_at", ""))} for t in templates])


async def handle_add_template(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    desc = body.get("description", "").strip()
    amount = body.get("amount")
    category = body.get("category", "")
    if not desc or not amount:
        return _json_response({"error": "description, amount required"}, 400)
    is_income = body.get("is_income", False)
    tid = await asyncio.to_thread(add_template, uid, desc, float(amount), category, bool(is_income))
    return _json_response({"ok": True, "id": tid})


async def handle_delete_template(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    tid = body.get("id")
    if not tid:
        return _json_response({"error": "id required"}, 400)
    ok = await asyncio.to_thread(delete_template, uid, int(tid))
    return _json_response({"ok": ok})


async def handle_apply_template(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    tid = body.get("id")
    if not tid:
        return _json_response({"error": "id required"}, 400)
    templates = await asyncio.to_thread(get_templates, uid)
    tpl = next((t for t in templates if t["id"] == int(tid)), None)
    if not tpl:
        return _json_response({"error": "template not found"}, 404)
    from database import add_transaction
    amount = float(tpl["amount"])
    # Доход — отрицательная сумма
    if tpl.get("is_income") and amount > 0:
        amount = -amount
    tx_id = await asyncio.to_thread(
        add_transaction, tpl["description"], amount, tpl["category"],
        "", uid
    )
    return _json_response({"ok": True, "tx_id": tx_id})


# ─── PIN ──────────────────────────────────────────────────


async def handle_get_pin(request):
    uid = request["user_id"]
    pin = await asyncio.to_thread(get_pin, uid)
    return _json_response({"has_pin": pin is not None, "pin_hash": pin or ""})


async def handle_set_pin(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    pin_hash = body.get("pin_hash", "")
    if body.get("action") == "delete":
        await asyncio.to_thread(delete_pin, uid)
        return _json_response({"ok": True, "deleted": True})
    if not pin_hash:
        return _json_response({"error": "pin_hash required"}, 400)
    await asyncio.to_thread(set_pin, uid, pin_hash)
    return _json_response({"ok": True})


# ─── Tags ─────────────────────────────────────────────────


async def handle_tags(request):
    uid = request["user_id"]
    tags = await asyncio.to_thread(get_all_tags, uid)
    return _json_response({"tags": tags})


async def handle_update_tags(request):
    uid = request["user_id"]
    try:
        body = await request.json()
    except Exception:
        return _json_response({"error": "invalid JSON"}, 400)
    tx_id = body.get("tx_id")
    tags = body.get("tags", "")
    if not tx_id:
        return _json_response({"error": "tx_id required"}, 400)
    ok = await asyncio.to_thread(update_transaction_tags, uid, int(tx_id), tags)
    return _json_response({"ok": ok})


# ─── Daily Limit ──────────────────────────────────────────


async def handle_daily_limit(request):
    uid = request["user_id"]
    from database import get_budgets, get_transactions_by_period
    budgets = await asyncio.to_thread(get_budgets, uid)
    total_budget = sum(b["monthly_limit"] for b in budgets) if budgets else 0
    txns = await asyncio.to_thread(get_transactions_by_period, uid, "month")
    spent = sum(t["amount"] for t in txns if t["amount"] > 0)
    now = datetime.now()
    import calendar
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    days_left = max(1, days_in_month - now.day + 1)
    remaining = max(0, total_budget - spent)
    daily = round(remaining / days_left)
    return _json_response({
        "total_budget": round(total_budget),
        "spent": round(spent),
        "remaining": round(remaining),
        "daily_limit": daily,
        "days_left": days_left,
    })


# ─── Streaks ──────────────────────────────────────────────


async def handle_streaks(request):
    uid = request["user_id"]
    from database import get_streaks
    data = await asyncio.to_thread(get_streaks, uid)
    return _json_response(data)


# ─── Salary Forecast ─────────────────────────────────────


async def handle_salary_forecast(request):
    uid = request["user_id"]
    salary_day = int(request.query.get("salary_day", 25))
    now = datetime.now()
    import calendar as cal
    days_in_month = cal.monthrange(now.year, now.month)[1]
    if now.day < salary_day:
        days_until = salary_day - now.day
    else:
        next_m = now.month % 12 + 1
        next_y = now.year + (1 if next_m == 1 else 0)
        days_until = (cal.monthrange(next_y, next_m)[1] - now.day) + salary_day
    start = now.replace(day=1).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    txns = await asyncio.to_thread(get_transactions_by_period, start, end, uid)
    spent = sum(t["amount"] for t in txns if t["amount"] > 0)
    budgets = await asyncio.to_thread(get_budgets, uid)
    total_budget = sum(b["monthly_limit"] for b in budgets) if budgets else 0
    subs = await asyncio.to_thread(get_subscriptions, uid)
    sub_list = subs.get("subscriptions", subs) if isinstance(subs, dict) else subs
    upcoming_subs = 0
    for s in sub_list:
        try:
            du = s.get("days_until", 999)
            if isinstance(du, (int, float)) and du <= days_until:
                upcoming_subs += s.get("amount", 0)
        except Exception:
            pass
    remaining = max(0, total_budget - spent - upcoming_subs)
    daily = round(remaining / max(1, days_until))
    return _json_response({
        "days_until_salary": days_until,
        "salary_day": salary_day,
        "remaining_budget": round(remaining),
        "upcoming_subscriptions": round(upcoming_subs),
        "daily_allowance": daily,
    })


# ─── Shopping ─────────────────────────────────────────────


async def handle_shopping(request):
    uid = request["user_id"]
    from database import get_shopping_items
    items = await asyncio.to_thread(get_shopping_items, uid)
    return _json_response({"items": items})


async def handle_add_shopping(request):
    uid = request["user_id"]
    body = await request.json()
    name = body.get("name", "").strip()
    price = float(body.get("price", 0))
    if not name:
        return _json_response({"error": "name required"}, 400)
    from database import add_shopping_item
    sid = await asyncio.to_thread(add_shopping_item, uid, name, price)
    return _json_response({"ok": True, "id": sid})


async def handle_toggle_shopping(request):
    uid = request["user_id"]
    body = await request.json()
    item_id = body.get("id")
    if not item_id:
        return _json_response({"error": "id required"}, 400)
    from database import toggle_shopping_item
    await asyncio.to_thread(toggle_shopping_item, uid, int(item_id))
    return _json_response({"ok": True})


async def handle_delete_shopping(request):
    uid = request["user_id"]
    body = await request.json()
    item_id = body.get("id")
    if not item_id:
        return _json_response({"error": "id required"}, 400)
    from database import delete_shopping_item
    await asyncio.to_thread(delete_shopping_item, uid, int(item_id))
    return _json_response({"ok": True})


# ─── Debts ────────────────────────────────────────────────


async def handle_debts(request):
    uid = request["user_id"]
    from database import get_debts
    debts = await asyncio.to_thread(get_debts, uid)
    return _json_response({"debts": debts})


async def handle_add_debt(request):
    uid = request["user_id"]
    body = await request.json()
    person = body.get("person", "").strip()
    amount = float(body.get("amount", 0))
    direction = body.get("direction", "owe")
    note = body.get("note", "").strip()
    if not person or not amount:
        return _json_response({"error": "person and amount required"}, 400)
    from database import add_debt
    did = await asyncio.to_thread(add_debt, uid, person, amount, direction, note)
    return _json_response({"ok": True, "id": did})


async def handle_pay_debt(request):
    uid = request["user_id"]
    body = await request.json()
    debt_id = body.get("id")
    if not debt_id:
        return _json_response({"error": "id required"}, 400)
    from database import pay_debt
    await asyncio.to_thread(pay_debt, uid, int(debt_id))
    return _json_response({"ok": True})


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
    app.router.add_get("/api/analytics", handle_analytics)
    app.router.add_get("/api/goals", handle_goals)
    app.router.add_get("/api/subscriptions", handle_subscriptions)
    app.router.add_post("/api/subscriptions/renew", handle_subscription_renew)
    app.router.add_get("/api/calendar", handle_calendar)
    app.router.add_get("/api/calendar/day", handle_calendar_day)
    app.router.add_get("/api/challenges", handle_challenges)
    app.router.add_get("/api/rates", handle_rates)
    app.router.add_get("/api/convert", handle_convert)
    app.router.add_post("/api/transactions", handle_add_transaction)
    app.router.add_post("/api/subscriptions", handle_add_subscription)
    app.router.add_post("/api/challenges", handle_add_challenge)
    app.router.add_get("/api/export", handle_export_csv)
    app.router.add_post("/api/goals", handle_add_goal)
    app.router.add_post("/api/budgets", handle_set_budget)
    app.router.add_post("/api/subscriptions/delete", handle_delete_subscription)
    app.router.add_post("/api/budgets/delete", handle_delete_budget)
    app.router.add_post("/api/goals/delete", handle_delete_goal)
    app.router.add_post("/api/goals/topup", handle_topup_goal)
    app.router.add_get("/api/trends", handle_trends)
    app.router.add_get("/api/forecast", handle_forecast)
    app.router.add_get("/api/recommendations", handle_recommendations)
    app.router.add_post("/api/transactions/edit", handle_edit_transaction)
    app.router.add_post("/api/transactions/delete", handle_delete_transaction)
    app.router.add_get("/api/categories", handle_categories)
    app.router.add_get("/api/deposits", handle_deposits)
    app.router.add_post("/api/deposits", handle_add_deposit)
    app.router.add_post("/api/deposits/delete", handle_delete_deposit)
    app.router.add_get("/api/transactions/search", handle_search_transactions)
    app.router.add_get("/api/report/year", handle_yearly_report)
    app.router.add_get("/api/alerts", handle_alerts)
    app.router.add_post("/api/alerts", handle_add_alert)
    app.router.add_post("/api/alerts/delete", handle_delete_alert)
    app.router.add_get("/api/wallets", handle_wallets)
    app.router.add_post("/api/wallets", handle_add_wallet)
    app.router.add_post("/api/wallets/delete", handle_delete_wallet)
    app.router.add_get("/api/transfers", handle_transfers)
    app.router.add_post("/api/transfers", handle_create_transfer)
    app.router.add_get("/api/templates", handle_templates)
    app.router.add_post("/api/templates", handle_add_template)
    app.router.add_post("/api/templates/delete", handle_delete_template)
    app.router.add_post("/api/templates/apply", handle_apply_template)
    app.router.add_get("/api/pin", handle_get_pin)
    app.router.add_post("/api/pin", handle_set_pin)
    app.router.add_get("/api/tags", handle_tags)
    app.router.add_post("/api/tags", handle_update_tags)
    app.router.add_get("/api/daily-limit", handle_daily_limit)
    app.router.add_get("/api/streaks", handle_streaks)
    app.router.add_get("/api/forecast/salary", handle_salary_forecast)
    app.router.add_get("/api/shopping", handle_shopping)
    app.router.add_post("/api/shopping", handle_add_shopping)
    app.router.add_post("/api/shopping/toggle", handle_toggle_shopping)
    app.router.add_post("/api/shopping/delete", handle_delete_shopping)
    app.router.add_get("/api/debts", handle_debts)
    app.router.add_post("/api/debts", handle_add_debt)
    app.router.add_post("/api/debts/pay", handle_pay_debt)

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
