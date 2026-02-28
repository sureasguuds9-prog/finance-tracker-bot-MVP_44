"""Smart Finance Tracker — главный модуль CLI-приложения."""

from tabulate import tabulate

from database import init_db, add_transaction, get_all_transactions, delete_transaction
from parser import parse_expense, CATEGORY_KEYWORDS
from analytics import (
    get_summary_this_month,
    get_summary_last_n_days,
    get_top_expenses,
    get_expenses_by_category,
    get_total_expenses,
)

# CLI работает в однопользовательском режиме (user_id = 0)
CLI_USER_ID = 0


def print_header():
    """Вывести заголовок приложения."""
    print()
    print("=" * 55)
    print("   Smart Finance Tracker")
    print("   Умный трекер личных финансов")
    print("=" * 55)


def print_menu():
    """Вывести главное меню."""
    print()
    print("  1. Добавить трату")
    print("  2. История операций")
    print("  3. Аналитика за месяц")
    print("  4. Аналитика за неделю")
    print("  5. Топ крупных трат")
    print("  6. Расходы по категориям (все)")
    print("  7. Удалить запись")
    print("  8. Список категорий")
    print("  0. Выход")
    print()


def handle_add_expense():
    """Обработать добавление траты."""
    print("\nОпишите трату (например: 'купил кофе за 300 рублей'):")
    text = input("  > ").strip()
    if not text:
        print("  Пустой ввод, отменено.")
        return

    result = parse_expense(text)
    if result is None:
        print("  Не удалось определить сумму. Попробуйте указать сумму явно.")
        return

    print(f"\n  Распознано:")
    print(f"    Сумма:     {result['amount']:.2f} руб.")
    print(f"    Категория: {result['category']}")

    # Подтверждение или корректировка
    confirm = input("\n  Сохранить? (да/нет/изменить категорию): ").strip().lower()

    if confirm in ("нет", "н", "no", "n"):
        print("  Отменено.")
        return

    if confirm in ("изменить", "изменить категорию", "и"):
        categories = list(CATEGORY_KEYWORDS.keys()) + ["Другое"]
        print("\n  Доступные категории:")
        for i, cat in enumerate(categories, 1):
            print(f"    {i}. {cat}")
        try:
            choice = int(input("  Номер категории: ")) - 1
            if 0 <= choice < len(categories):
                result["category"] = categories[choice]
            else:
                print("  Неверный номер, оставляем исходную категорию.")
        except ValueError:
            print("  Неверный ввод, оставляем исходную категорию.")

    tx_id = add_transaction(
        raw_description=result["raw_description"],
        amount=result["amount"],
        category=result["category"],
        user_id=CLI_USER_ID,
    )
    print(f"\n  Сохранено! (ID: {tx_id})")
    print(f"    {result['amount']:.2f} руб. — {result['category']}")


def handle_history():
    """Показать историю операций."""
    transactions = get_all_transactions(CLI_USER_ID)
    if not transactions:
        print("\n  Нет записей.")
        return

    rows = []
    for t in transactions:
        date_str = t["created_at"][:10]
        rows.append([t["id"], date_str, t["raw_description"][:40], f"{t['amount']:.2f}", t["category"]])

    print()
    print(tabulate(
        rows,
        headers=["ID", "Дата", "Описание", "Сумма", "Категория"],
        tablefmt="simple",
        numalign="right",
    ))
    print(f"\n  Всего записей: {len(transactions)}")
    print(f"  Общая сумма:  {get_total_expenses(transactions):.2f} руб.")


def handle_monthly_summary():
    """Показать аналитику за текущий месяц."""
    summary = get_summary_this_month(CLI_USER_ID)
    _print_summary(summary)


def handle_weekly_summary():
    """Показать аналитику за последнюю неделю."""
    summary = get_summary_last_n_days(7, CLI_USER_ID)
    _print_summary(summary)


def _print_summary(summary: dict):
    """Вывести сводку."""
    print(f"\n  Период: {summary['period']}")
    print(f"  Операций: {summary['count']}")
    print(f"  Общая сумма: {summary['total']:.2f} руб.")

    if summary["by_category"]:
        print("\n  По категориям:")
        rows = []
        for cat in summary["by_category"]:
            bar = ">" * int(cat["percent"] / 5)
            rows.append([cat["category"], f"{cat['total']:.2f}", cat["operations"], f"{cat['percent']}%", bar])
        print(tabulate(
            rows,
            headers=["Категория", "Сумма", "Операций", "%", ""],
            tablefmt="simple",
            numalign="right",
        ))
    else:
        print("  Нет данных за этот период.")


def handle_top_expenses():
    """Показать топ крупных трат."""
    top = get_top_expenses(10, CLI_USER_ID)
    if not top:
        print("\n  Нет записей.")
        return

    rows = []
    for t in top:
        date_str = str(t["created_at"])[:10]
        rows.append([date_str, t["raw_description"][:40], f"{t['amount']:.2f}", t["category"]])

    print("\n  Топ крупных трат:")
    print(tabulate(
        rows,
        headers=["Дата", "Описание", "Сумма", "Категория"],
        tablefmt="simple",
        numalign="right",
    ))


def handle_category_breakdown():
    """Показать расходы по всем категориям."""
    by_cat = get_expenses_by_category(user_id=CLI_USER_ID)
    if not by_cat:
        print("\n  Нет записей.")
        return

    total = sum(c["total"] for c in by_cat)
    print(f"\n  Все расходы по категориям (всего: {total:.2f} руб.):\n")

    rows = []
    for cat in by_cat:
        bar = ">" * int(cat["percent"] / 3)
        rows.append([cat["category"], f"{cat['total']:.2f}", cat["operations"], f"{cat['percent']}%", bar])

    print(tabulate(
        rows,
        headers=["Категория", "Сумма", "Операций", "%", ""],
        tablefmt="simple",
        numalign="right",
    ))


def handle_delete():
    """Удалить запись по ID."""
    try:
        tx_id = int(input("\n  Введите ID записи для удаления: "))
    except ValueError:
        print("  Неверный ID.")
        return

    if delete_transaction(tx_id, CLI_USER_ID):
        print(f"  Запись #{tx_id} удалена.")
    else:
        print(f"  Запись #{tx_id} не найдена.")


def handle_categories():
    """Показать список категорий."""
    categories = list(CATEGORY_KEYWORDS.keys()) + ["Другое"]
    print("\n  Категории расходов:")
    for i, cat in enumerate(categories, 1):
        print(f"    {i}. {cat}")


def main():
    """Главный цикл приложения."""
    init_db()
    print_header()

    handlers = {
        "1": handle_add_expense,
        "2": handle_history,
        "3": handle_monthly_summary,
        "4": handle_weekly_summary,
        "5": handle_top_expenses,
        "6": handle_category_breakdown,
        "7": handle_delete,
        "8": handle_categories,
    }

    while True:
        print_menu()
        choice = input("  Выберите действие: ").strip()

        if choice in ("0", "выход", "exit", "q"):
            print("\n  До свидания!")
            break

        handler = handlers.get(choice)
        if handler:
            handler()
        else:
            print("  Неизвестная команда. Попробуйте снова.")


if __name__ == "__main__":
    main()
