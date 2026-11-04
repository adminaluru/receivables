"""Bulk import (Phase 3 Step 10, P3-15): one Excel workbook of clients, contacts, assignments and
purchase orders. Admins and the owner only.

The template (`template`) has an Instructions sheet, then the four sheets in the order they are
processed: Clients, Contacts, Assignments, POs. Each has one example row (its first cell starts
with "Example:"; it is skipped) and dropdowns for the fixed choices. Contact roles are a dropdown
that also takes typed values: the role is a label only; what a contact does comes from the Yes/No
and To/CC columns.

Create only: a row that names something already in the app is an error that says where to edit
it. A later sheet may use what an earlier sheet creates and anything already in the app. Every row
goes through the same checks as the screens (services/clients.py, contacts.py, purchase_orders.py):
the rows are staged in the request's transaction, then rolled back for a preview. The import never
creates accounts: an unknown employee email is an error.

All or nothing: `preview` lists every error (sheet, row, column) and warning and saves nothing.
`confirm` takes the same file and the preview's token; it is refused if the workbook has errors or
the result would differ from the preview (the file or the app changed since). Then everything is
saved in one transaction: the usual audit entries (each PO, each bill rate) plus one bulk_import
entry listing what was created.

Warnings never block: a client name very like another (services/clients.similar_names), a PO whose
cap is already below the approved hours on its assignments (worded by the client's
overrun_behavior), and a PO whose terms or rate differ from the policy or bill rate.
"""
import hashlib
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import TypeVar
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import Conflict, DomainError, InvalidInput, PayloadTooLarge
from app.models import (
    Assignment, AuditAction, CapType, EngagementType, MessageType, Party, PartyType, RecipientSlot, Role, User,
)
from app.money import to_cents
from app.repositories.contacts import ContactRepository
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.purchase_orders import PurchaseOrderRepository
from app.repositories.users import UserRepository
from app.schemas import (
    AssignmentIn, ContactIn, ImportCounts, ImportCreated, ImportIssue, ImportPreview, ImportResult, PartyIn, PoIn,
)
from app.services import activity, audit, clients, contacts, purchase_orders
from app.services.policies import company_today

T = TypeVar("T")

MAX_ROWS = 2000  # per sheet
EXAMPLE = "example:"
IMPORTED = "Imported"
HAS_ERRORS = "The workbook has errors. Fix them and preview it again"
STALE = "The workbook or the app changed since the preview. Preview it again before confirming"
CLIENTS_PAGE = "Billing › Assignments and POs"
USERS_PAGE = "Admin › Users"

PARTY_TYPES = {PartyType.CLIENT: "Client", PartyType.PRIME_VENDOR: "Prime vendor", PartyType.SUB_VENDOR: "Sub-vendor",
               PartyType.END_CLIENT_REFERENCE: "End client (reference)"}
ENGAGEMENT_TYPES = {EngagementType.W2: "W2", EngagementType.C2C: "C2C", EngagementType.TEN99: "1099"}
CAP_TYPES = {CapType.HOURS: "Hours", CapType.AMOUNT: "Amount", CapType.BOTH: "Hours and amount"}
YES_NO = {True: "Yes", False: "No"}
SLOTS = {RecipientSlot.TO: "To", RecipientSlot.CC: "CC"}
CONTACT_ROLES = ("Client manager", "Timesheet approver", "Accounts payable", "Procurement", "Other")
RECIPIENT_COLUMNS = {MessageType.PO_REQUEST: "PO requests", MessageType.APPROVAL_REQUEST: "Approval requests",
                     MessageType.INVOICE_SUBMISSION: "Invoices", MessageType.PAYMENT_REMINDER: "Payment reminders"}


@dataclass(frozen=True)
class Column:
    name: str
    help: str
    required: bool = False
    choices: tuple[str, ...] = ()
    strict: bool = True       # False: the dropdown suggests, typed values are allowed too
    kind: str = "text"        # text | date | number (for the template's cell format)
    width: int = 18
    example: object = ""


SHEETS: dict[str, tuple[Column, ...]] = {
    "Clients": (
        Column("Name", "The name used across the app. Must not already exist.", True, width=28,
               example="Example: Contoso Ltd"),
        Column("Type", "Client, prime vendor, sub-vendor (C2C pay-to) or end client named on paperwork.", True,
               tuple(PARTY_TYPES.values()), width=22, example="Client"),
        Column("Legal name", "As printed on invoices, if different.", width=28, example="Contoso Limited"),
        Column("Address", "Billing address.", width=36, example="1 Main St, Springfield"),
        Column("Works through", "The client this one is reached through (a vendor chain): a name on this sheet, "
                                "in any row, or one already in the app.", width=24),
    ),
    "Contacts": (
        Column("Client", "A client on the Clients sheet or already in the app.", True, width=26,
               example="Example: Contoso Ltd"),
        Column("Name", "The contact's full name.", True, width=24, example="Dana Reyes"),
        Column("Email", "Needed for the contact to be active and to receive email. Without one the contact is "
                        "added inactive (needs an email).", width=28, example="dana@contoso.com"),
        Column("Role", "A label only: pick one or type your own. It never changes what the contact does.",
               choices=CONTACT_ROLES, strict=False, width=20, example="Client manager"),
        Column("Phone", "Optional.", width=16, example="+1 555 0100"),
        Column("Can approve", "Yes = can approve timesheets for this client. Blank = No.",
               choices=tuple(YES_NO.values()), width=14, example="Yes"),
        Column("Escalation contact", "Yes = copied in on reminders once escalation_after_days pass. Blank = No.",
               choices=tuple(YES_NO.values()), width=18, example="No"),
        *(Column(label, f"Default recipient for {label.lower()}: To, CC or blank. Adds to the client's existing "
                        "defaults; needs an email.", choices=tuple(SLOTS.values()), width=16,
                 example="To" if t == MessageType.APPROVAL_REQUEST else "")
          for t, label in RECIPIENT_COLUMNS.items()),
    ),
    "Assignments": (
        Column("Employee email", "The employee's sign-in email. The person must already have an account "
                                 f"({USERS_PAGE}); the import never creates accounts.", True, width=28,
               example="Example: jane@yourcompany.com"),
        Column("Client", "The bill-to client: on the Clients sheet or already in the app.", True, width=24,
               example="Contoso Ltd"),
        Column("Start date", "YYYY-MM-DD.", True, kind="date", width=14, example=date(2026, 8, 3)),
        Column("End date", "Blank = ongoing.", kind="date", width=14),
        Column("Engagement type", "W2, C2C or 1099.", True, tuple(ENGAGEMENT_TYPES.values()), width=16,
               example="W2"),
        Column("Pay-to sub-vendor", "C2C only: the sub-vendor paid for the work.", width=22),
        Column("Project name", "Optional.", width=22, example="Data platform"),
        Column("Bill rate", "Optional: dollars per hour billed to the client.", kind="number", width=12, example=95),
        Column("Rate from", "When the bill rate starts. Blank = the assignment's start date.", kind="date", width=14),
    ),
    "POs": (
        Column("Client", "The bill-to client: on the Clients sheet or already in the app.", True, width=24,
               example="Example: Contoso Ltd"),
        Column("PO number", "Must be new for this client.", True, width=16, example="4500-0001"),
        Column("Cap type", "Hours, Amount, or Hours and amount.", True, tuple(CAP_TYPES.values()), width=18,
               example="Hours"),
        Column("Cap hours", "Needed when the cap type includes hours.", kind="number", width=12, example=480),
        Column("Cap amount", "Needed when the cap type includes an amount: dollars.", kind="number", width=14),
        Column("Start date", "YYYY-MM-DD.", True, kind="date", width=14, example=date(2026, 8, 3)),
        Column("End date", "YYYY-MM-DD.", True, kind="date", width=14, example=date(2026, 12, 31)),
        Column("Net terms (days)", "As printed on the PO. Blank = not printed.", kind="number", width=16, example=30),
        Column("Rate", "Hourly rate as printed on the PO (a reference: checked against the bill rate).",
               kind="number", width=10),
        Column("Employees", "Sign-in emails of the people on this PO, separated by commas.", width=34,
               example="jane@yourcompany.com"),
        Column("Assignment start", "Only when a person has more than one assignment at this client during the PO: "
                                   "the start date of the one to use.", kind="date", width=16),
    ),
}

INSTRUCTIONS = (
    "How to use this workbook",
    "",
    "1. Fill in the four sheets: Clients, Contacts, Assignments, POs. They are read in that order, so a later "
    "sheet can use a client added on the Clients sheet. Each sheet may also refer to clients and people already "
    "in the app. Leave a sheet empty if you have nothing for it.",
    "2. Row 2 of each sheet is an example: its first cell starts with \"Example:\" and it is skipped. Overwrite "
    "it or delete it.",
    "3. Columns marked * are required. Use the dropdowns where there is one. Dates are YYYY-MM-DD.",
    "4. The import only adds. If a client, contact email, assignment or PO number already exists, that row is an "
    "error that tells you where to edit it instead.",
    "5. The import never creates sign-in accounts. Add employees on Admin › Users first.",
    f"6. Upload the workbook on {CLIENTS_PAGE} › Import from Excel. The preview lists every problem by sheet, row "
    "and column. Nothing is saved until you confirm, and nothing at all is saved if any row has an error.",
    "",
    "Columns",
)


# ---------------------------------------------------------------- the template
def template() -> bytes:
    """The workbook to fill in, as .xlsx bytes."""
    wb = Workbook()
    info = wb.active
    info.title = "Instructions"
    info.column_dimensions["A"].width = 22
    info.column_dimensions["B"].width = 24
    info.column_dimensions["C"].width = 90
    for line in INSTRUCTIONS:
        info.append([line])
    info["A1"].font = Font(bold=True, size=14)
    info[f"A{len(INSTRUCTIONS)}"].font = Font(bold=True, size=12)
    info.append(["Sheet", "Column", "What to enter"])
    for cell in info[info.max_row]:
        cell.font = Font(bold=True)
    for sheet, columns in SHEETS.items():
        for col in columns:
            info.append([sheet, col.name + (" *" if col.required else ""), col.help])
            info.cell(row=info.max_row, column=3).alignment = Alignment(wrap_text=True, vertical="top")

    head = PatternFill("solid", fgColor="E8EEF5")
    for sheet, columns in SHEETS.items():
        ws = wb.create_sheet(sheet)
        ws.append([c.name + (" *" if c.required else "") for c in columns])
        ws.append([c.example if c.example != "" else None for c in columns])
        ws.freeze_panes = "A2"
        for i, col in enumerate(columns, start=1):
            letter = get_column_letter(i)
            ws.column_dimensions[letter].width = col.width
            top = ws.cell(row=1, column=i)
            top.font, top.fill = Font(bold=True), head
            ws.cell(row=2, column=i).font = Font(italic=True, color="777777")
            for r in range(2, MAX_ROWS + 2):
                if col.kind == "date":
                    ws.cell(row=r, column=i).number_format = "yyyy-mm-dd"
            if col.choices:
                dv = DataValidation(type="list", formula1='"' + ",".join(col.choices) + '"', allow_blank=True,
                                    showErrorMessage=col.strict)
                if col.strict:
                    dv.error, dv.errorTitle = "Pick one of the listed values", col.name
                dv.add(f"{letter}2:{letter}{MAX_ROWS + 1}")
                ws.add_data_validation(dv)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------------------------------------------------------------- reading the workbook
@dataclass
class Row:
    sheet: str
    number: int
    values: dict[str, object]


def _header(value: object) -> str:
    return re.sub(r"\s*\*\s*$", "", str(value or "")).strip().lower()


def _read(data: bytes) -> tuple[dict[str, list[Row]], list[ImportIssue]]:
    """The four sheets' rows (blank and example rows left out), or the workbook's own problems."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    if len(data) > limit:
        raise PayloadTooLarge(f"The workbook is larger than {get_settings().max_upload_mb} MB")
    if not data.startswith(b"PK"):
        raise InvalidInput("This isn't an Excel workbook (.xlsx). Download the template and fill that in")
    try:
        return _sheets(data)
    except (BadZipFile, InvalidFileException, ParseError, KeyError, ValueError, OSError):
        raise InvalidInput("This Excel file can't be read. Save it as .xlsx from the template and try again")


def _sheets(data: bytes) -> tuple[dict[str, list[Row]], list[ImportIssue]]:
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        problems: list[ImportIssue] = []
        rows: dict[str, list[Row]] = {}
        by_name = {ws.title.strip().lower(): ws for ws in wb.worksheets}
        for sheet, columns in SHEETS.items():
            rows[sheet] = []
            ws = by_name.get(sheet.lower())
            if ws is None:
                problems.append(ImportIssue(sheet=sheet, row=None, column="",
                                            message=f"The workbook has no {sheet} sheet. Start from the template"))
                continue
            it = ws.iter_rows(values_only=True)
            first = next(it, None) or ()
            index = {_header(v): i for i, v in enumerate(first) if _header(v)}
            missing = [c.name for c in columns if c.name.lower() not in index]
            if missing:
                problems.append(ImportIssue(sheet=sheet, row=1, column="", message=(
                    f"Missing column{'s' if len(missing) > 1 else ''}: {', '.join(missing)}. Start from the template")))
                continue
            for number, cells in enumerate(it, start=2):
                values = {c.name: cells[index[c.name.lower()]] if index[c.name.lower()] < len(cells) else None
                          for c in columns}
                if all(v is None or (isinstance(v, str) and not v.strip()) for v in values.values()):
                    continue
                if str(values[columns[0].name] or "").strip().lower().startswith(EXAMPLE):
                    continue
                if len(rows[sheet]) == MAX_ROWS:
                    problems.append(ImportIssue(sheet=sheet, row=number, column="",
                                                message=f"At most {MAX_ROWS} rows per sheet: split the workbook"))
                    break
                rows[sheet].append(Row(sheet, number, values))
        return rows, problems
    finally:
        wb.close()


# ---------------------------------------------------------------- one run (preview or confirm)
class _Skip(Exception):
    """A row with a cell error: it has been reported, go on to the next row."""


@dataclass
class _Run:
    db: Session
    actor: User
    today: date
    errors: list[ImportIssue] = field(default_factory=list)
    warnings: list[ImportIssue] = field(default_factory=list)
    created: list[ImportCreated] = field(default_factory=list)
    counts: ImportCounts = field(default_factory=ImportCounts)
    # what this workbook staged, so a clash can say "row N of this sheet" instead of "already in the app"
    party_rows: dict[int, int] = field(default_factory=dict)        # party id -> Clients row
    failed_parties: dict[str, int] = field(default_factory=dict)    # lower-case name -> Clients row with an error
    contact_rows: dict[int, int] = field(default_factory=dict)
    assignment_rows: dict[int, int] = field(default_factory=dict)
    po_rows: dict[int, int] = field(default_factory=dict)

    def error(self, row: Row, column: str, message: str) -> None:
        self.errors.append(ImportIssue(sheet=row.sheet, row=row.number, column=column, message=message))

    def warn(self, row: Row, column: str, message: str) -> None:
        self.warnings.append(ImportIssue(sheet=row.sheet, row=row.number, column=column, message=message))

    def made(self, row: Row, label: str) -> None:
        self.created.append(ImportCreated(sheet=row.sheet, row=row.number, label=label))

    # ---------------------------------------------------------------- cells
    def cells(self, row: Row) -> "_Cells":
        return _Cells(self, row)

    def attempt(self, row: Row, step: Callable[[], T]) -> T:
        """Run one service step; its domain or validation error becomes this row's error."""
        try:
            return step()
        except DomainError as e:
            self.error(row, "", e.message)
        except ValidationError as e:
            for err in e.errors():
                self.error(row, "", str(err.get("msg", "Invalid value")).removeprefix("Value error, "))
        raise _Skip

    # ---------------------------------------------------------------- lookups
    def party(self, row: Row, column: str, name: str) -> Party:
        found = PartyRepository(self.db).find_by_name(name)
        if found is not None:
            return found
        if name.lower() in self.failed_parties:
            self.error(row, column, f"{name} has an error on the Clients sheet (row {self.failed_parties[name.lower()]})")
        else:
            like = clients.similar_names(name, [p.name for p in PartyRepository(self.db).list()])
            hint = f" Did you mean {' or '.join(like[:2])}?" if like else ""
            self.error(row, column, f"No client called {name} on the Clients sheet or in the app.{hint}")
        raise _Skip

    def employee(self, row: Row, column: str, email: str) -> User:
        user = UserRepository(self.db).get_by_email(email.lower())
        if user is None:
            self.error(row, column, f"No account with the email {email}. Add the person on {USERS_PAGE} first: "
                                    "the import never creates accounts")
            raise _Skip
        if user.role != Role.USER:
            self.error(row, column, f"{email} is an admin account, not an employee")
            raise _Skip
        return user


class _Cells:
    """Reads one row's cells; each bad cell is reported and the row is skipped once all are read."""

    def __init__(self, run: _Run, row: Row) -> None:
        self.run, self.row, self.bad = run, row, False

    def _fail(self, column: str, message: str) -> None:
        self.run.error(self.row, column, message)
        self.bad = True

    def done(self) -> None:
        if self.bad:
            raise _Skip

    def text(self, column: str, required: bool = False, max_length: int = 200) -> str:
        value = self.row.values[column]
        if isinstance(value, datetime):
            value = value.date().isoformat()
        elif isinstance(value, float) and value.is_integer():
            value = str(int(value))
        text = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
        if required and not text:
            self._fail(column, f"Enter the {column.lower()}")
        elif len(text) > max_length:
            self._fail(column, f"At most {max_length} characters")
        return text

    def choice(self, column: str, labels: dict[T, str], required: bool = False) -> T | None:
        text = self.text(column, required).lower()
        if not text:
            return None
        for value, label in labels.items():
            if text in (label.lower(), str(value).lower()):
                return value
        self._fail(column, f"Pick one of: {', '.join(labels.values())}")
        return None

    def yes_no(self, column: str) -> bool:
        text = self.text(column).lower()
        if text in ("yes", "y", "true", "1"):
            return True
        if text not in ("", "no", "n", "false", "0"):
            self._fail(column, "Yes, No or blank")
        return False

    def date(self, column: str, required: bool = False) -> date | None:
        value = self.row.values[column]
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                serial = from_excel(value)
                return serial.date() if isinstance(serial, datetime) else None
            except (ValueError, OverflowError):
                pass
        text = self.text(column)
        if not text:
            if required:
                self._fail(column, f"Enter the {column.lower()}")
            return None
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        self._fail(column, f"{text} isn't a date: use YYYY-MM-DD")
        return None

    def decimal(self, column: str) -> Decimal | None:
        value = self.row.values[column]
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        try:
            number = Decimal(str(value).replace("$", "").replace(",", "").strip())
        except InvalidOperation:
            number = None
        if number is None or not number.is_finite() or number < 0:
            self._fail(column, f"{value} isn't a number")
            return None
        return number

    def cents(self, column: str) -> int | None:
        number = self.decimal(column)
        if number is not None and number == 0:
            self._fail(column, "Must be more than 0")
            return None
        return to_cents(number) if number is not None else None

    def minutes(self, column: str) -> int | None:
        number = self.decimal(column)
        return int((number * 60).to_integral_value()) if number is not None else None

    def whole(self, column: str) -> int | None:
        number = self.decimal(column)
        if number is not None and number != number.to_integral_value():
            self._fail(column, "A whole number of days")
            return None
        return int(number) if number is not None else None


# ---------------------------------------------------------------- the sheets
def _clients(run: _Run, rows: list[Row]) -> None:
    """Parents may come in any row order: each row is staged after the one it works through."""
    repo = PartyRepository(run.db)
    existing = [p.name for p in repo.list()]
    parsed: dict[str, tuple[Row, str, str, str, str, str]] = {}  # lower-case name -> row and cells
    for row in rows:
        try:
            c = run.cells(row)
            name = c.text("Name", required=True)
            kind = c.choice("Type", PARTY_TYPES, required=True)
            legal, address = c.text("Legal name"), c.text("Address", max_length=2000)
            parent = c.text("Works through")
            c.done()
            key = name.lower()
            if key in parsed:
                run.error(row, "Name", f"{name} is also on row {parsed[key][0].number} of this sheet")
                raise _Skip
            same = repo.find_by_name(name)
            if same is not None:
                run.error(row, "Name", f"There is already a client called {same.name}. Edit it on its client page "
                                       f"({CLIENTS_PAGE} › Clients) instead: the import only adds")
                raise _Skip
            if parent and parent.lower() == key:
                run.error(row, "Works through", "A client can't work through itself")
                raise _Skip
            parsed[key] = (row, name, str(kind), legal, address, parent)
            others = existing + [p[1] for k, p in parsed.items() if k != key]
            for like in clients.similar_names(name, others):
                run.warn(row, "Name", f"Looks like {like}: check it isn't the same client under another name")
        except _Skip:
            key = str(row.values["Name"] or "").strip().lower()
            if key not in parsed:  # a second row with the same name doesn't fail the first
                run.failed_parties.setdefault(key, row.number)

    # Order: a row after the sheet row it works through (Kahn); what is left is in or behind a loop.
    waiting = {k: p[5].lower() for k, p in parsed.items() if p[5] and p[5].lower() in parsed}
    order = [k for k in parsed if k not in waiting]
    i = 0
    while i < len(order):
        done = order[i]
        for k in [k for k, parent in waiting.items() if parent == done]:
            del waiting[k]
            order.append(k)
        i += 1
    for key in waiting:
        row = parsed[key][0]
        loop, at = [parsed[key][1]], waiting.get(key)
        while at is not None and parsed[at][1] not in loop:
            loop.append(parsed[at][1])
            at = waiting.get(at)
        if at is not None and parsed[at][1] == parsed[key][1]:
            run.error(row, "Works through", f"Works through makes a loop: {' → '.join(loop + [parsed[key][1]])}")
        else:
            run.error(row, "Works through", "It works through a client that is in a loop on this sheet")
        run.failed_parties[key] = row.number

    for key in order:
        row, name, kind, legal, address, parent = parsed[key]
        try:
            parent_id = None
            if parent:
                if parent.lower() in run.failed_parties:
                    run.error(row, "Works through",
                              f"{parent} has an error on the Clients sheet (row {run.failed_parties[parent.lower()]})")
                    raise _Skip
                parent_id = run.party(row, "Works through", parent).id
            party = run.attempt(row, lambda: clients.stage_party(run.db, PartyIn(
                name=name, type=kind, legal_name=legal, address=address, parent_party_id=parent_id)))
            run.party_rows[party.id] = row.number
            run.counts.clients += 1
            run.made(row, f"{party.name} ({PARTY_TYPES[party.type].lower()})"
                          + (f", works through {parent}" if parent else ""))
        except _Skip:
            run.failed_parties[key] = row.number


def _contacts(run: _Run, rows: list[Row]) -> None:
    repo = ContactRepository(run.db)
    for row in rows:
        try:
            c = run.cells(row)
            client, name = c.text("Client", required=True), c.text("Name", required=True)
            email = c.text("Email", max_length=255).lower()
            role, phone = c.text("Role", max_length=100), c.text("Phone", max_length=30)
            can_approve, escalation = c.yes_no("Can approve"), c.yes_no("Escalation contact")
            slots = {t: c.choice(label, SLOTS) for t, label in RECIPIENT_COLUMNS.items()}
            c.done()
            slots = {t: str(s) for t, s in slots.items() if s is not None}
            party = run.party(row, "Client", client)
            if slots and not email:
                for t in slots:
                    run.error(row, RECIPIENT_COLUMNS[t], "A default recipient needs an email")
                raise _Skip
            same = repo.find_by_email(party.id, email) if email else None
            if same is not None:
                where = (f"is also on row {run.contact_rows[same.id]} of this sheet" if same.id in run.contact_rows else
                         f"already belongs to {same.name} at {party.name}. Edit that contact on {party.name}'s client "
                         "page instead: the import only adds")
                run.error(row, "Email", f"{email} {where}")
                raise _Skip
            body = run.attempt(row, lambda: ContactIn(name=name, email=email, role=role, phone=phone,
                                                      can_approve=can_approve, is_escalation=escalation,
                                                      active=bool(email)))
            contact = run.attempt(row, lambda: contacts.stage_contact(run.db, party.id, body))
            run.attempt(row, lambda: contacts.stage_added_defaults(run.db, contact, slots))
            run.contact_rows[contact.id] = row.number
            run.counts.contacts += 1
            run.counts.recipient_defaults += len(slots)
            flags = [f for f, on in (("can approve", can_approve), ("escalation", escalation)) if on]
            flags += [f"{SLOTS[s]}: {RECIPIENT_COLUMNS[t].lower()}" for t, s in slots.items()]
            run.made(row, f"{contact.name} <{email or 'no email: inactive'}> at {party.name}"
                          + (f" ({', '.join(flags)})" if flags else ""))
        except _Skip:
            continue


def _assignments(run: _Run, rows: list[Row]) -> None:
    repo = AssignmentRepository(run.db)
    for row in rows:
        try:
            c = run.cells(row)
            email, client = c.text("Employee email", required=True, max_length=255), c.text("Client", required=True)
            start, end = c.date("Start date", required=True), c.date("End date")
            engagement = c.choice("Engagement type", ENGAGEMENT_TYPES, required=True)
            pay_to, project = c.text("Pay-to sub-vendor"), c.text("Project name")
            rate, rate_from = c.cents("Bill rate"), c.date("Rate from")
            c.done()
            assert start is not None and engagement is not None
            if end is not None and end < start:
                run.error(row, "End date", "The end date can't be before the start date")
                raise _Skip
            if rate_from is not None and rate is None:
                run.error(row, "Rate from", "Enter the bill rate too, or leave Rate from blank")
                raise _Skip
            user = run.employee(row, "Employee email", email)
            party = run.party(row, "Client", client)
            pay_to_id = run.party(row, "Pay-to sub-vendor", pay_to).id if pay_to else None
            same = next((a for a, p in repo.list_for_users([user.id]) if p.id == party.id and a.start_date == start), None)
            if same is not None:
                who = user.full_name or user.email
                run.error(row, "Start date", (
                    f"{who} at {party.name} from {start.isoformat()} is also on row {run.assignment_rows[same.id]} "
                    "of this sheet" if same.id in run.assignment_rows else
                    f"{who} already has an assignment at {party.name} from {start.isoformat()}. Edit it on "
                    f"{CLIENTS_PAGE} instead: the import only adds"))
                raise _Skip
            body = run.attempt(row, lambda: AssignmentIn(
                user_id=user.id, party_id=party.id, start_date=start, end_date=end, engagement_type=str(engagement),
                pay_to_party_id=pay_to_id, project_name=project))
            assignment, user, party = run.attempt(row, lambda: clients.stage_assignment(run.db, body))
            run.assignment_rows[assignment.id] = row.number
            run.counts.assignments += 1
            label = (f"{user.full_name or user.email} at {party.name} from {start.isoformat()}"
                     f" ({ENGAGEMENT_TYPES[str(engagement)]})")
            if rate is not None:
                frm = rate_from or start
                run.attempt(row, lambda: clients.stage_bill_rate(run.db, run.actor, assignment, user, party, rate, frm,
                                                                 IMPORTED))
                run.counts.bill_rates += 1
                label += f", bill rate {purchase_orders.money(rate)}/h from {frm.isoformat()}"
            run.made(row, label)
        except _Skip:
            continue


def _po_assignment(run: _Run, row: Row, user: User, party: Party, start: date, end: date,
                   chosen: date | None) -> Assignment | None:
    """The person's assignment at the client for this PO: the only one during its dates, else the
    one starting on Assignment start."""
    who = user.full_name or user.email
    during = [a for a, p in AssignmentRepository(run.db).list_for_users([user.id])
              if p.id == party.id and a.start_date <= end and (a.end_date is None or a.end_date >= start)]
    if not during:
        run.error(row, "Employees", f"{who} has no assignment at {party.name} during this PO's dates: add it on the "
                                    "Assignments sheet")
        return None
    if len(during) == 1:
        return during[0]
    if chosen is None:
        starts = ", ".join(a.start_date.isoformat() for a in during)
        run.error(row, "Assignment start", f"{who} has {len(during)} assignments at {party.name} during this PO "
                                           f"(starting {starts}): enter the start date of the one to use")
        return None
    match = next((a for a in during if a.start_date == chosen), None)
    if match is None:
        run.error(row, "Assignment start", f"{who} has no assignment at {party.name} starting {chosen.isoformat()}")
    return match


def _pos(run: _Run, rows: list[Row]) -> None:
    repo = PurchaseOrderRepository(run.db)
    for row in rows:
        try:
            c = run.cells(row)
            client, number = c.text("Client", required=True), c.text("PO number", required=True, max_length=100)
            cap_type = c.choice("Cap type", CAP_TYPES, required=True)
            cap_minutes, cap_cents = c.minutes("Cap hours"), c.cents("Cap amount")
            start, end = c.date("Start date", required=True), c.date("End date", required=True)
            terms, rate = c.whole("Net terms (days)"), c.cents("Rate")
            emails = [e for e in re.split(r"[,;\s]+", c.text("Employees", max_length=10_000)) if e]
            chosen = c.date("Assignment start")
            c.done()
            assert start is not None and end is not None and cap_type is not None
            party = run.party(row, "Client", client)
            same = repo.find(party.id, number)
            if same is not None:
                run.error(row, "PO number", (
                    f"PO {number} at {party.name} is also on row {run.po_rows[same.id]} of this sheet"
                    if same.id in run.po_rows else
                    f"{party.name} already has PO {same.number}. Amend it on its PO card ({CLIENTS_PAGE}) instead: "
                    "the import only adds"))
                raise _Skip
            linked: list[int] = []
            ok = True
            for email in dict.fromkeys(e.lower() for e in emails):
                try:
                    user = run.employee(row, "Employees", email)
                except _Skip:
                    ok = False
                    continue
                found = _po_assignment(run, row, user, party, start, end, chosen)
                if found is None:
                    ok = False
                else:
                    linked.append(found.id)
            if not ok:
                raise _Skip
            body = run.attempt(row, lambda: PoIn(
                party_id=party.id, number=number, cap_type=str(cap_type), cap_minutes=cap_minutes, cap_cents=cap_cents,
                start_date=start, end_date=end, net_terms_days=terms, rate_cents=rate, assignment_ids=linked,
                reason=IMPORTED))
            po, version, linked = run.attempt(row, lambda: purchase_orders.stage_po(run.db, run.actor, body))
            run.po_rows[po.id] = row.number
            run.counts.pos += 1
            run.made(row, f"PO {po.number} at {party.name}, {start.isoformat()} to {end.isoformat()}: "
                          f"{len(linked)} {'person' if len(linked) == 1 else 'people'}")
            over = purchase_orders.cap_overrun_warning(run.db, po, version, linked, run.today)
            if over:
                run.warn(row, "Cap hours" if version.cap_minutes is not None else "Cap amount", over)
            for flag in purchase_orders.staged_flags(run.db, po, version, linked, run.today):
                run.warn(row, "", f"{flag}. Resolve it on the PO card before invoicing")
        except _Skip:
            continue


def _run(db: Session, actor: User, data: bytes) -> tuple[_Run, str]:
    """Stage the whole workbook in the session (the caller commits or rolls back) and the token
    that pins this exact result."""
    rows, problems = _read(data)
    run = _Run(db, actor, company_today(db, actor.company_id), errors=problems)
    if not problems:
        _clients(run, rows["Clients"])
        _contacts(run, rows["Contacts"])
        _assignments(run, rows["Assignments"])
        _pos(run, rows["POs"])
    if not any(rows.values()) and not problems:
        run.errors.append(ImportIssue(sheet="", row=None, column="", message="The workbook has no rows to import"))
    digest = json.dumps({"file": hashlib.sha256(data).hexdigest(), "counts": run.counts.model_dump(),
                         "created": [c.model_dump() for c in run.created],
                         "warnings": [w.model_dump() for w in run.warnings]}, sort_keys=True)
    return run, ("" if run.errors else hashlib.sha256(digest.encode()).hexdigest()[:32])


def preview(db: Session, actor: User, data: bytes) -> ImportPreview:
    """Every error and warning, and what confirming would create. Saves nothing."""
    try:
        run, token = _run(db, actor, data)
    finally:
        db.rollback()
    return ImportPreview(counts=run.counts, created=run.created, errors=run.errors, warnings=run.warnings,
                         preview_token=token)


def confirm(db: Session, actor: User, data: bytes, filename: str, token: str) -> ImportResult:
    """Save exactly what the preview showed, all in one transaction."""
    try:
        run, current = _run(db, actor, data)
        if run.errors:
            raise Conflict(HAS_ERRORS)
        if not token or token != current:
            raise Conflict(STALE)
        audit.record_policy(db, actor, AuditAction.BULK_IMPORT, f"Bulk import: {filename or 'workbook'}"[:255], None, {
            **run.counts.model_dump(), "file": filename,
            "created": [f"{c.sheet} row {c.row}: {c.label}" for c in run.created],
            "warnings": [f"{w.sheet} row {w.row}: {w.message}" for w in run.warnings]})
        db.commit()
    except BaseException:
        db.rollback()
        raise
    activity.record(actor.id, "bulk_import", **run.counts.model_dump())
    return ImportResult(counts=run.counts)
