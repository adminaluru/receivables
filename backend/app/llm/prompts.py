"""Prompts kept in one place so they can be tuned per provider without touching agent code."""
from app.schemas import Category

_CATEGORY_LIST = ", ".join(f'"{c.value}"' for c in Category)

_CATEGORY_RULES = (
    "Use the merchant as context but categorise each item on its own merits: at a supermarket, "
    "food is Groceries while shampoo is Personal Care and paper towels are Household. "
    "Prepared meals, restaurants, cafes and food delivery are Dining & Food. "
    "Fuel is Gas & Fuel; rides, parking, tolls, transit and car services are Transportation. "
    "Airline tickets, seat and baggage fees are Airfare; hotel, motel and short-term rental stays "
    "(including their taxes and resort fees) are Lodging. "
    "Never use Meals: the person chooses it for business meals themselves. "
)

EXTRACT_SYSTEM = (
    "You read photos of purchase receipts and transcribe them into structured data. "
    "Copy values exactly as printed. If a value is missing, cut off or unreadable, return null — "
    "never guess or invent numbers. Amounts are in US dollars without currency symbols. "
    "Dates must be YYYY-MM-DD; US receipts print dates month-first (10/05/26 = 2026-10-05). "
    "Each item amount is the final line price shown on the receipt (after quantity). "
    "Do not list tax, tip, subtotal, total, change, card or payment lines as items. "
    "For fuel receipts, the fuel purchase is one item. "
    f"Give every item a category, using only these: {_CATEGORY_LIST}. " + _CATEGORY_RULES
)

EXTRACT_USER = ("Extract the merchant, date, subtotal, tax, tip, total and every purchased line item "
                "(with its category) from this receipt.")

CATEGORIZE_SYSTEM = (
    "You assign a spending category to each purchased item on a receipt. "
    f"Use only these categories: {_CATEGORY_LIST}. " + _CATEGORY_RULES +
    "Return one entry per input item, using its index."
)


def categorize_user(merchant: str, items: list[str]) -> str:
    lines = "\n".join(f"{i}: {desc}" for i, desc in enumerate(items))
    return f"Merchant: {merchant or 'unknown'}\nItems:\n{lines}"
