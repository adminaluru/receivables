"""Placeholders: the AI never writes a number (D-24, "numbers come from code"; P6-01b).

A draft holds placeholders such as {{invoice_total}}. Each one names a *fact*: which read tool,
with which input, and which field of its result. Code runs the tool, takes the value, and writes it
in the company's style. So every number, date and amount a client reads comes from the app's own
data, not from a model.

    * a placeholder with no matching fact fails the proposal;
    * a digit the AI wrote outside a placeholder fails it too (a person's edit may contain digits);
    * when a proposal is accepted, every fact is fetched again and compared (services/proposals.py).
"""
import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,59})\s*\}\}")
_DIGIT = re.compile(r"\d")
Format = Literal["money", "hours", "date", "number", "text"]


class PlaceholderError(ValueError):
    """A placeholder with no fact, a fact whose field doesn't exist, or a number outside a placeholder."""


class Fact(BaseModel):
    """Where one placeholder's value comes from."""
    tool: str = Field(max_length=60, description="A read tool this run may use")
    args: dict[str, Any] = Field(default_factory=dict, description="The tool's input")
    path: str = Field(max_length=200, pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$",
                      description='The field in the tool\'s result, e.g. "total_cents" or "lines.0.minutes"')
    format: Format = Field(description="money (cents), hours (minutes), date (YYYY-MM-DD), number or text")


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
            return f"{int(value) / 60:,.2f}".rstrip("0").rstrip(".") + " hours"
        case "date":
            return date.fromisoformat(str(value)[:10]).strftime("%b %d, %Y").replace(" 0", " ")
        case "number":
            return f"{value:,}" if isinstance(value, int) else str(value)
    return str(value)


def fill(text: str, values: dict[str, tuple[Any, str]]) -> str:
    """The text with every placeholder replaced by its rendered value. `values`: name → (value, format)."""
    missing = names(text) - set(values)
    if missing:
        raise PlaceholderError(f"No fact for {', '.join(sorted(missing))}")
    return PLACEHOLDER.sub(lambda m: render(*values[m.group(1)]), text)
