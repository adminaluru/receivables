"""Deterministic money and calendar maths. No LLM ever does arithmetic in this app."""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal


def to_cents(amount: float | Decimal | str | int) -> int:
    """Dollars -> integer cents, rounding half-up (avoids float drift such as 0.1+0.2)."""
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def pay_cents(minutes: int, rate_cents_per_hour: int) -> int:
    """Pay for `minutes` of work at an hourly rate, in cents, rounding half-up (exact — no floats)."""
    exact = Decimal(minutes) * Decimal(rate_cents_per_hour) / Decimal(60)
    return int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def week_start_sunday(d: date) -> date:
    """Sunday that starts the Sunday→Saturday week containing `d`.

    Python's weekday(): Mon=0 … Sun=6, so (weekday+1) % 7 gives days since Sunday.
    """
    return d - timedelta(days=(d.weekday() + 1) % 7)


def week_end_saturday(week_start: date) -> date:
    return week_start + timedelta(days=6)


def allocate_total(item_cents: list[int], total_cents: int) -> list[int]:
    """Spread the receipt total across line items in proportion to each item's amount.

    The difference between the receipt total and the sum of items (tax, tip, fees,
    discounts) is shared proportionally, so per-category totals add up to exactly what
    was paid. Largest-remainder rounding guarantees sum(result) == total_cents.
    """
    if not item_cents:
        return []
    items_sum = sum(item_cents)
    if items_sum == 0:
        # Nothing to weight by: split evenly.
        base, rem = divmod(total_cents, len(item_cents))
        return [base + (1 if i < rem else 0) for i in range(len(item_cents))]

    exact = [Decimal(c) * Decimal(total_cents) / Decimal(items_sum) for c in item_cents]
    floored = [int(x.to_integral_value(rounding="ROUND_FLOOR")) for x in exact]
    shortfall = total_cents - sum(floored)
    order = sorted(range(len(exact)), key=lambda i: exact[i] - floored[i], reverse=True)
    for i in order[:shortfall]:
        floored[i] += 1
    return floored
