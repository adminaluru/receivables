"""Every policy field (Phase 2 brief §2): its type, platform default, and the levels it may be set at.

Values are stored as JSON exactly as `clean` returns them: whole numbers as int, decimals as
strings ("1.5", never floats), dates as "YYYY-MM-DD", money as integer cents. `typed` turns a stored
value into what the engine computes with (Decimal, date). A field missing from a version is
inherited from the level above; at the top, the platform default applies.
"""
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from app.errors import InvalidInput
from app.models import PolicyScope, ProposalAction
from app.schemas import Category

COMPANY, PARTY, ASSIGNMENT = PolicyScope.COMPANY, PolicyScope.PARTY, PolicyScope.ASSIGNMENT

# Groups in the order the Policies screen shows them (UI spec 4.10).
GROUPS = {
    "payment": "Payment",
    "invoicing": "Invoicing",
    "time_rates": "Time and rates",
    "approvals_pos": "Approvals and POs",
    "expenses": "Expenses",
    "tax_currency": "Tax and currency",
    "alerts_agents": "Alerts and agents",
}

# Agent autonomy per action (D-24 decision 1). "act": code accepts the proposal and the normal
# accept path carries it out; allowed only for ProposalAction.ACT_ALLOWED.
AUTONOMY = ("off", "propose", "act")
# Before Phase 6 Step 4 the levels were suggest / draft / act: both old ones read as propose
# (migration 0033 also wrote a new version; past versions are never changed).
LEGACY_AUTONOMY = {"suggest": "propose", "draft": "propose"}


def autonomy_level(level: object) -> object:
    """A stored level as it reads today (suggest and draft are propose)."""
    return LEGACY_AUTONOMY.get(level, level) if isinstance(level, str) else level
_ACTION = re.compile(r"[a-z][a-z0-9_]{0,49}")
_CURRENCY = re.compile(r"[A-Z]{3}")
# Literal text plus {YYYY} and {seq} or {seq:N} (zero-padded to N digits).
_FORMAT_TEXT = re.compile(r"[A-Za-z0-9\-_/.#]*")
_FORMAT_TOKEN = re.compile(r"\{(YYYY|seq|seq:[1-8])\}")


@dataclass(frozen=True)
class PolicyField:
    name: str
    group: str
    label: str
    kind: str  # int | bool | choice | date | decimal | money | text | text_list | choice_list | int_list | autonomy | number_format | currency
    default: object
    levels: tuple[str, ...]
    choices: tuple[str, ...] = ()
    minimum: int | Decimal | None = None
    maximum: int | Decimal | None = None
    nullable: bool = False  # None is a valid value (e.g. "no deadline")
    help: str = ""
    max_length: int = 200
    max_items: int = 20
    extra: dict = field(default_factory=dict)
    # Retired: can't be set any more and is hidden from the editor, but old versions keep their
    # values (versions never change), so it stays in the registry to read them.
    retired: str = ""  # why, and what replaces it


def _f(name: str, group: str, label: str, kind: str, default: object, levels: tuple[str, ...], **kw) -> PolicyField:
    return PolicyField(name=name, group=group, label=label, kind=kind, default=default, levels=levels, **kw)


FIELDS: tuple[PolicyField, ...] = (
    # ---- payment
    _f("payment_terms_days", "payment", "Payment terms (days)", "int", 30, (COMPANY, PARTY), minimum=0, maximum=365,
       help="Net days until payment is due."),
    _f("terms_counted_from", "payment", "Terms counted from", "choice", "invoice_date", (COMPANY, PARTY),
       choices=("invoice_date", "receipt_date"),
       help="Receipt date = the day the client received the invoice."),
    _f("pay_when_paid", "payment", "Pay when paid", "bool", False, (COMPANY, PARTY)),
    # ---- invoicing
    _f("invoice_frequency", "invoicing", "Invoice frequency", "choice", "monthly", (PARTY,),
       choices=("weekly", "biweekly", "semi_monthly", "monthly")),
    _f("period_anchor_date", "invoicing", "Biweekly periods start on", "date", None, (PARTY,), nullable=True,
       help="Required for biweekly invoicing: the first day of any one period."),
    _f("submission_window_days", "invoicing", "Submission window (days)", "int", None, (PARTY,), nullable=True,
       minimum=1, maximum=366, help="Days after the period ends to submit the invoice. Empty = no deadline."),
    _f("missed_window_effect", "invoicing", "If the window is missed", "choice", "none", (PARTY,),
       choices=("none", "void")),
    _f("require_timesheet_attachment", "invoicing", "Attach the timesheet to the invoice", "bool", False, (PARTY,)),
    _f("submission_channel", "invoicing", "Invoices are submitted by", "choice", "email", (PARTY,),
       choices=("email", "portal")),
    _f("portal_name", "invoicing", "Portal name", "text", "", (PARTY,), max_length=100,
       help="Required when invoices go through a portal (e.g. Beeline)."),
    _f("invoice_number_format", "invoicing", "Invoice number format", "number_format", "INV-{YYYY}-{seq}", (COMPANY,),
       max_length=40, help="Must contain {YYYY} and {seq} (or {seq:4} for 0001): numbers restart each year."),
    _f("show_bank_details", "invoicing", "Show bank details on invoices", "bool", False, (COMPANY, PARTY)),
    _f("resubmission_numbering", "invoicing", "A rejected invoice is resubmitted with", "choice", "same",
       (COMPANY, PARTY), choices=("same", "new"),
       help="Same: it keeps its number. New: the rejected number is voided and a new one is issued."),
    _f("dispute_window_days", "invoicing", "Dispute window (days)", "int", None, (PARTY,), nullable=True,
       minimum=1, maximum=366),
    # ---- time and rates
    _f("overtime_weekly_threshold_hours", "time_rates", "Overtime after (hours a week)", "decimal", "40",
       (COMPANY, PARTY), minimum=Decimal(0), maximum=Decimal(168), extra={"whole_minutes": True}),
    _f("overtime_billable", "time_rates", "Overtime is billable", "bool", True, (PARTY, ASSIGNMENT)),
    _f("overtime_multiplier", "time_rates", "Overtime multiplier", "decimal", "1.5", (PARTY, ASSIGNMENT),
       minimum=Decimal(1), maximum=Decimal(5)),
    _f("holidays_billable", "time_rates", "Holidays are billable", "bool", False, (PARTY,)),
    _f("time_off_billable", "time_rates", "Time off is billable", "bool", False, (PARTY,)),
    # ---- approvals and POs
    _f("approval_channel", "approvals_pos", "Client approval by", "choice", None, (PARTY,), nullable=True,
       choices=("email", "signed_timesheet", "portal", "mixed")),
    _f("authorised_approvers", "approvals_pos", "Authorised approvers", "text_list", [], (PARTY,),
       help="Names, emails or roles.",
       retired="Retired: approvers are now the client's contacts marked \"can approve\" (Clients page)."),
    _f("require_client_approval", "approvals_pos", "Client approval required", "bool", True, (PARTY, ASSIGNMENT),
       help="Off: internally approved hours are billed without the client's confirmation."),
    _f("approval_reminder_every_days", "approvals_pos", "Remind the approver every (days)", "int", 2, (PARTY,),
       minimum=1, maximum=30, help="Approval reminders go out automatically, at most 3, each with a new link."),
    _f("approval_due_rule", "approvals_pos", "Approval due", "text", "", (PARTY,),
       help='e.g. "Monday after week end".'),
    _f("escalation_after_days", "approvals_pos", "Escalate reminders after (days)", "int", 2, (COMPANY, PARTY),
       minimum=1, maximum=60,
       help="The first reminder goes To only; after this many days without action, the next one copies in "
            "the escalation contact."),
    _f("po_required", "approvals_pos", "A PO is required", "bool", True, (COMPANY, PARTY)),
    _f("po_cap_type", "approvals_pos", "PO cap on", "choice", None, (PARTY, ASSIGNMENT), nullable=True,
       choices=("hours", "amount", "both")),
    _f("overrun_behavior", "approvals_pos", "Hours beyond the PO cap", "choice", "hold_for_amendment",
       (COMPANY, PARTY), choices=("hold_for_amendment", "block")),
    # ---- expenses
    _f("expenses_billable", "expenses", "Expenses are billable", "choice", "no", (PARTY,), choices=("yes", "no", "some")),
    _f("billable_expense_categories", "expenses", "Billable expense categories", "choice_list", [], (PARTY,),
       choices=tuple(c.value for c in Category)),
    _f("receipt_required_above", "expenses", "Receipt required above", "money", 0, (COMPANY,), minimum=0,
       maximum=10_000_000),
    _f("expense_markup_pct", "expenses", "Expense markup (%)", "decimal", "0", (PARTY,),
       minimum=Decimal(0), maximum=Decimal(100)),
    # ---- tax and currency
    _f("currency", "tax_currency", "Currency", "currency", "USD", (COMPANY, PARTY)),
    _f("tax_applicable", "tax_currency", "Tax applies", "bool", False, (PARTY,)),
    # ---- alerts and agents (used in Phase 6, stored now)
    _f("unbilled_aging_alert_days", "alerts_agents", "Unbilled work alerts (days)", "int_list", [30, 60, 90],
       (COMPANY,), minimum=1, maximum=3650, max_items=10),
    # Deadline guard lead times (Step 7). Calendar days: no holiday-aware business-day count exists
    # yet (P6-24). The warning starts at 2 so its step and the 1-day step never merge (owner 2026-11-17).
    _f("deadline_warning_days", "alerts_agents", "Submission deadline warning (days)", "int", 7, (COMPANY, PARTY),
       minimum=2, maximum=90,
       help="Days before a client's submission deadline that the Deadline guard first flags it. A second "
            "flag comes 1 day before."),
    _f("po_end_warning_days", "alerts_agents", "PO end warning (days)", "int", 14, (COMPANY, PARTY),
       minimum=1, maximum=180,
       help="Days before a purchase order ends that the Deadline guard flags it, if someone is assigned past the end."),
    _f("agent_autonomy", "alerts_agents", "Agent autonomy", "autonomy", {}, (COMPANY,), max_items=50,
       help="Action or agent → off, propose or act, e.g. internal_flag: act or deadline_guard: propose. Actions "
            "not listed: propose. Act only for internal flags and staff reminders. The Deadline guard is off in "
            "production until turned on here."),
)
BY_NAME: dict[str, PolicyField] = {f.name: f for f in FIELDS}


def defaults() -> dict[str, object]:
    return {f.name: f.default for f in FIELDS}


# ---------------------------------------------------------------- validation
def _bad(f: PolicyField, why: str) -> InvalidInput:
    return InvalidInput(f"{f.label}: {why}")


def _range(f: PolicyField, value: int | Decimal) -> None:
    if f.minimum is not None and value < f.minimum:
        raise _bad(f, f"must be at least {f.minimum}")
    if f.maximum is not None and value > f.maximum:
        raise _bad(f, f"must be at most {f.maximum}")


def _int(f: PolicyField, v: object) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise _bad(f, "enter a whole number")
    _range(f, v)
    return v


def _decimal(f: PolicyField, v: object) -> str:
    # Floats are refused: 33.33 has no exact binary form. Send decimals as strings ("1.5").
    if isinstance(v, bool) or not isinstance(v, (str, int)):
        raise _bad(f, 'enter a number as text, e.g. "1.5"')
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        raise _bad(f, "enter a number") from None
    if not d.is_finite():
        raise _bad(f, "enter a number")
    _range(f, d)
    if f.extra.get("whole_minutes") and (d * 60) != (d * 60).to_integral_value():
        raise _bad(f, "must be a whole number of minutes (e.g. 37.5, not 37.33)")
    if d.as_tuple().exponent < -4:
        raise _bad(f, "use at most 4 decimal places")
    return format(d.normalize(), "f")


def _text(f: PolicyField, v: object) -> str:
    if not isinstance(v, str):
        raise _bad(f, "enter text")
    v = v.strip()
    if len(v) > f.max_length:
        raise _bad(f, f"at most {f.max_length} characters")
    return v


def _list(f: PolicyField, v: object) -> list:
    if not isinstance(v, list):
        raise _bad(f, "enter a list")
    if len(v) > f.max_items:
        raise _bad(f, f"at most {f.max_items} entries")
    return v


def _number_format(f: PolicyField, v: object) -> str:
    text = _text(f, v)
    tokens = _FORMAT_TOKEN.findall(text)
    literal = _FORMAT_TOKEN.sub("", text)
    if not _FORMAT_TEXT.fullmatch(literal):
        raise _bad(f, "use letters, digits, - _ / . # and the {YYYY} and {seq} placeholders only")
    if tokens.count("YYYY") != 1 or sum(t.startswith("seq") for t in tokens) != 1:
        raise _bad(f, "include {YYYY} and {seq} exactly once each (numbers restart every year)")
    return text


def _clean_one(f: PolicyField, v: object) -> object:
    if v is None:
        if f.nullable:
            return None
        raise _bad(f, "a value is required")
    match f.kind:
        case "int":
            return _int(f, v)
        case "money":
            return _int(f, v)
        case "bool":
            if not isinstance(v, bool):
                raise _bad(f, "must be true or false")
            return v
        case "choice":
            if v not in f.choices:
                raise _bad(f, f"must be one of {', '.join(f.choices)}")
            return v
        case "date":
            if not isinstance(v, str):
                raise _bad(f, "enter a date as YYYY-MM-DD")
            try:
                return date.fromisoformat(v).isoformat()
            except ValueError:
                raise _bad(f, "enter a date as YYYY-MM-DD") from None
        case "decimal":
            return _decimal(f, v)
        case "text":
            return _text(f, v)
        case "currency":
            if not isinstance(v, str) or not _CURRENCY.fullmatch(v):
                raise _bad(f, "use a three-letter code such as USD")
            return v
        case "number_format":
            return _number_format(f, v)
        case "text_list":
            items = [_text(f, x) for x in _list(f, v)]
            return [x for x in items if x]
        case "choice_list":
            items = _list(f, v)
            for x in items:
                if x not in f.choices:
                    raise _bad(f, f"{x!r} is not one of the receipts' categories")
            return sorted(set(items), key=f.choices.index)
        case "int_list":
            items = [_int(f, x) for x in _list(f, v)]
            if not items:
                raise _bad(f, "enter at least one")
            return sorted(set(items))
        case "autonomy":
            if not isinstance(v, dict) or len(v) > f.max_items:
                raise _bad(f, f"a map of at most {f.max_items} actions")
            v = {action: autonomy_level(level) for action, level in v.items()}
            for action, level in v.items():
                if not isinstance(action, str) or not _ACTION.fullmatch(action) or level not in AUTONOMY:
                    raise _bad(f, "each action (lower_case_name) maps to off, propose or act")
                if level == "act" and action not in ProposalAction.ACT_ALLOWED and action not in _agent_keys():
                    raise _bad(f, f"{action} can't be set to act: only {' and '.join(ProposalAction.ACT_ALLOWED)} can")
            return dict(sorted(v.items()))
    raise AssertionError(f"unknown field kind {f.kind}")


def _agent_keys() -> set[str]:
    """Registered agents as agent_autonomy keys ("deadline_guard"): an agent may be set to act too, since
    a proposal gets the lower of its agent's and its action's levels (agents/core/autonomy.py)."""
    from app.agents.core.agents import AGENTS
    return {name.replace("-", "_") for name in AGENTS}


def clean(values: dict[str, object], level: str) -> dict[str, object]:
    """The values of one version at `level`, validated and normalised. Unknown fields, fields not
    allowed at this level and wrong types are refused; so are rules that need a partner field."""
    out: dict[str, object] = {}
    for name, value in values.items():
        f = BY_NAME.get(name)
        if f is None:
            raise InvalidInput(f"Unknown policy field: {name}")
        if f.retired:
            raise InvalidInput(f"{f.label} can't be set any more. {f.retired}")
        if level not in f.levels:
            raise InvalidInput(f"{f.label} can't be set for {_LEVEL_WORDS[level]}")
        out[name] = _clean_one(f, value)
    _check_partners(out)
    return out


_LEVEL_WORDS = {COMPANY: "the company", PARTY: "a client", ASSIGNMENT: "an assignment"}

# (field, value that needs a partner, partner field, message). Both fields of each pair are set at
# the same level (party), so a version is checked on its own values.
_PARTNERS: tuple[tuple[str, object, str, str], ...] = (
    ("invoice_frequency", "biweekly", "period_anchor_date", "Biweekly invoicing needs the date a period starts on"),
    ("submission_channel", "portal", "portal_name", "Name the portal the invoices are submitted through"),
    ("missed_window_effect", "void", "submission_window_days", "A window that voids invoices needs a number of days"),
)


def _check_partners(values: dict[str, object]) -> None:
    for name, trigger, partner, message in _PARTNERS:
        if values.get(name) == trigger and not values.get(partner):
            raise InvalidInput(message)


# ---------------------------------------------------------------- reading
_TYPED: dict[str, Callable[[object], object]] = {
    "decimal": lambda v: Decimal(v),
    "date": lambda v: date.fromisoformat(v),
    "autonomy": lambda v: {k: autonomy_level(x) for k, x in dict(v).items()},  # old versions: suggest/draft → propose
}


def typed(name: str, value: object) -> object:
    """A stored value as the engine computes with it: Decimal for decimals, date for dates."""
    if value is None:
        return None
    convert = _TYPED.get(BY_NAME[name].kind)
    return convert(value) if convert else value
