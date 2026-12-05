"""Placeholders: the AI never writes a number (D-24, "numbers come from code"; P6-01b).

A draft holds placeholders such as {{invoice_total}}. Each one names a *fact*: which read tool,
with which input, and which field of its result. Code runs the tool, takes the value, and writes it
in the company's style. So every number, date and amount a client reads comes from the app's own
data, not from a model.

    * a placeholder with no matching fact fails the proposal;
    * a digit the AI wrote outside a placeholder fails it too (a person's edit may contain digits);
    * a placeholder carries its unit ("1 hour", "20.5 hours", "$1,200.00"): writing the unit again
      around it ("{{hours}} hours", "${{total}}") fails it, for the AI and for a person's edit alike;
    * when a proposal is accepted, every fact is fetched again and compared (services/proposals.py);
    * a fact *counted from today* (days left, days overdue, age: `counted` "until" or "since") stores
      the date it counts to or from and the time zone of "today". Its number is worked out when the
      proposal is viewed, so it is always current, and it is never compared at accept (the date it
      counts from is a stable fact of its own, compared as usual).
"""
import re
from datetime import date, datetime
from typing import Any, Literal

from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,59})\s*\}\}")
_DIGIT = re.compile(r"\d")
Format = Literal["money", "hours", "date", "number", "text", "days_left", "days", "people"]


class PlaceholderError(ValueError):
    """A placeholder with no fact, a fact whose field doesn't exist, or a number outside a placeholder."""


class Fact(BaseModel):
    """Where one placeholder's value comes from."""
    tool: str = Field(max_length=60, description="A read tool this run may use")
    args: dict[str, Any] = Field(default_factory=dict, description="The tool's input")
    path: str = Field(max_length=200, pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$",
                      description='The field in the tool\'s result, e.g. "total_cents" or "lines.0.minutes"')
    format: Format = Field(description="money (cents), hours (minutes), date (YYYY-MM-DD), number, text, "
                                       "days_left / days (a count of days), people (a count of people)")
    counted: Literal["until", "since"] | None = Field(
        default=None, description='Counted from today: "until" or "since" the date at `path`, in the time zone '
                                  "at `zone_path`. Format days_left or days")
    zone_path: str | None = Field(default=None, max_length=200, pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$",
                                  description="With counted: the field holding the time zone of today")

    @model_validator(mode="after")
    def _counted_needs_a_zone(self) -> "Fact":
        if (self.counted is None) != (self.zone_path is None):
            raise ValueError("A counted fact needs zone_path, and only a counted fact has one")
        if self.counted is not None and self.format not in ("days_left", "days"):
            raise ValueError("A counted fact is shown as days_left or days")
        return self


def counted_now(fact: dict, now: datetime) -> int:
    """A counted fact's number today: days until (or since) its stored date, in its stored time zone."""
    today = now.astimezone(ZoneInfo(fact["zone"])).date()
    anchor = date.fromisoformat(str(fact["value"])[:10])
    return (anchor - today).days if fact["counted"] == "until" else (today - anchor).days


def names(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(text))


def stray_digits(text: str) -> bool:
    """True when the text has a digit outside its placeholders."""
    return bool(_DIGIT.search(PLACEHOLDER.sub("", text)))


def extract(result: Any, path: str) -> Any:
    """The value at `path` in a tool's result (models are read as JSON, lists by index)."""
    node: Any = _plain(result)
    for part in path.split("."):
        if isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            raise PlaceholderError(f"The tool's result has no field {path!r}")
    if isinstance(node, (dict, list)):
        raise PlaceholderError(f"{path!r} is not a single value")
    return node


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def render(value: Any, fmt: str) -> str:
    """One value as a client reads it (the style the app's own client emails use)."""
    if value is None:
        return "not set"
    match fmt:
        case "money":
            return f"${int(value) / 100:,.2f}"
        case "hours":
            number = f"{int(value) / 60:,.2f}".rstrip("0").rstrip(".")
            return f"{number} {'hour' if number == '1' else 'hours'}"
        case "date":
            return date.fromisoformat(str(value)[:10]).strftime("%b %d, %Y").replace(" 0", " ")
        case "number":
            return f"{value:,}" if isinstance(value, int) else str(value)
        case "days_left":
            return days_left(int(value))
        case "days":
            return count(int(value), "day", "days")
        case "people":
            return count(int(value), "person", "people")
    return str(value)


def count(n: float, one: str, many: str) -> str:
    """A number with its unit: "1 day", "3 days", "8.5 hours", "2 people"."""
    number = f"{n:,.2f}".rstrip("0").rstrip(".")
    return f"{number} {one if number == '1' else many}"


def days_left(n: int) -> str:
    """Days left before a deadline, as a noun phrase: "less than 1 day" (the last day), "1 day", "3 days"."""
    return "less than 1 day" if n <= 0 else count(n, "day", "days")


# A placeholder already carries its unit ("20.5 hours", "$1,200.00"): the text around it must not add it
# again ("{{hours}} hours" would read "20.5 hours hours").
_UNIT_AFTER = {"hours": re.compile(r"\s*(hours?|hrs?)\b", re.IGNORECASE),
               "money": re.compile(r"\s*(dollars?|usd)\b", re.IGNORECASE),
               "days_left": re.compile(r"\s*days?\b", re.IGNORECASE), "days": re.compile(r"\s*days?\b", re.IGNORECASE),
               "people": re.compile(r"\s*(people|persons?)\b", re.IGNORECASE)}
_UNIT_BEFORE = {"money": re.compile(r"(\$|\busd)\s*$", re.IGNORECASE)}


def doubled_units(text: str, values: dict[str, tuple[Any, str]]) -> list[str]:
    """Each placeholder whose unit the text writes again, in plain words."""
    out = []
    for m in PLACEHOLDER.finditer(text):
        fmt = values.get(m.group(1), (None, ""))[1]
        after, before = _UNIT_AFTER.get(fmt), _UNIT_BEFORE.get(fmt)
        if (after and after.match(text, m.end())) or (before and before.search(text[:m.start()])):
            out.append(f"{{{{{m.group(1)}}}}} already includes its unit: don't write it again around the placeholder")
    return out


def fill(text: str, values: dict[str, tuple[Any, str]]) -> str:
    """The text with every placeholder replaced by its rendered value. `values`: name → (value, format).
    Refused when a placeholder has no value, or its unit is written again around it."""
    missing = names(text) - set(values)
    if missing:
        raise PlaceholderError(f"No fact for {', '.join(sorted(missing))}")
    doubled = doubled_units(text, values)
    if doubled:
        raise PlaceholderError("; ".join(doubled))
    return PLACEHOLDER.sub(lambda m: render(*values[m.group(1)]), text)
