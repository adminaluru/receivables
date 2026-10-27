"""LangGraph receipt pipeline.

    extract ──► validate ──► categorize ──► request_review ──► human_review ──► save ──► END
       │                                                    (interrupt: waits
       └── on error ──► mark_failed ──► END                  for the user)

AI is used only where judgement is needed (reading the image, choosing categories).
Validation, allocation and weekly totals are plain deterministic code.

State is checkpointed to SQLite, so a receipt paused for review survives a server restart.
Adding a future agent = add a node/edge here, or compile a second graph alongside this one.
"""
import logging
import sqlite3
from datetime import date, timedelta
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from app.config import get_settings
from app import storage
from app.images import prepare_for_model
from app.db import session_factory
from app.llm.receipt_ai import get_receipt_ai
from app.money import to_cents
from app.schemas import Category, DraftLineItem, ExtractedReceipt, ReceiptConfirm, ReceiptDraft
from app.services import receipts as receipt_service

logger = logging.getLogger(__name__)

# Tolerance for "items + tax + tip == total" before we warn the user (rounding, small fees).
_MISMATCH_TOLERANCE_CENTS = 5


class ReceiptState(TypedDict, total=False):
    receipt_id: int
    image_path: str
    mime_type: str
    draft: dict[str, Any]       # ReceiptDraft as JSON-able dict
    ai_categories: list[str | None]  # category the extractor gave each item (same order); None = not given
    warnings: list[str]
    error: str
    confirmed: dict[str, Any]   # ReceiptConfirm as JSON-able dict


# ------------------------------------------------------------------ nodes
def extract_node(state: ReceiptState) -> ReceiptState:
    try:
        image, mime = prepare_for_model(storage.read_image(state["image_path"]), state["mime_type"])
        extracted = get_receipt_ai().extract(image, mime)
    except Exception as exc:  # boundary: any model/provider/IO failure becomes a FAILED receipt, logged in full
        logger.exception("Extraction failed for receipt %s", state["receipt_id"])
        return {"error": f"Could not read the receipt automatically ({type(exc).__name__}). You can enter it manually."}
    priced = [i for i in extracted.items if i.amount is not None]
    return {"draft": _to_draft(extracted).model_dump(mode="json"), "warnings": [], "error": "",
            "ai_categories": [_parse_category(i.category) for i in priced]}


_CATEGORY_BY_NAME = {c.value.lower(): c for c in Category}


def _parse_category(raw: str | None) -> str | None:
    """Map the model's label to a Category, forgiving case/spacing ("gas & fuel"). None if unknown."""
    if not raw:
        return None
    cat = _CATEGORY_BY_NAME.get(" ".join(raw.split()).lower())
    return cat.value if cat else None


def _to_draft(x: ExtractedReceipt) -> ReceiptDraft:
    parsed_date: date | None = None
    if x.date:
        try:
            parsed_date = date.fromisoformat(x.date.strip())
        except ValueError:
            parsed_date = None
    items = [
        DraftLineItem(description=i.description.strip() or "Item", amount_cents=max(to_cents(i.amount), 0))
        for i in x.items
        if i.amount is not None
    ]
    return ReceiptDraft(
        merchant=(x.merchant or "").strip(),
        receipt_date=parsed_date,
        subtotal_cents=to_cents(x.subtotal) if x.subtotal is not None else 0,
        tax_cents=to_cents(x.tax) if x.tax is not None else 0,
        tip_cents=to_cents(x.tip) if x.tip is not None else 0,
        total_cents=to_cents(x.total) if x.total is not None else 0,
        line_items=items,
    )


def validate_node(state: ReceiptState) -> ReceiptState:
    draft = ReceiptDraft.model_validate(state["draft"])
    warnings: list[str] = []
    items_sum = sum(li.amount_cents for li in draft.line_items)

    if draft.receipt_date is None:
        warnings.append("Date could not be read — please enter it.")
    else:
        today = date.today()
        if draft.receipt_date > today + timedelta(days=1):
            warnings.append("Date is in the future — check day/month order.")
        elif draft.receipt_date < today - timedelta(days=366):
            warnings.append("Date is more than a year old — please double-check.")

    if draft.total_cents == 0 and items_sum > 0:
        draft.total_cents = items_sum + draft.tax_cents + draft.tip_cents
        warnings.append("Total was not found; calculated from items + tax + tip.")
    if not draft.line_items and draft.total_cents > 0:
        draft.line_items = [DraftLineItem(description=draft.merchant or "Receipt total", amount_cents=draft.total_cents)]
        warnings.append("No line items found; the whole receipt was recorded as one item.")
    if draft.line_items and draft.total_cents > 0:
        diff = draft.total_cents - (items_sum + draft.tax_cents + draft.tip_cents)
        if abs(diff) > _MISMATCH_TOLERANCE_CENTS:
            warnings.append(
                f"Items + tax + tip differ from the total by ${abs(diff) / 100:.2f} "
                "(discounts, fees or a misread line). The difference is shared across items."
            )
    if draft.total_cents == 0:
        warnings.append("Total could not be read — please enter it.")

    return {"draft": draft.model_dump(mode="json"), "warnings": warnings}


def categorize_node(state: ReceiptState) -> ReceiptState:
    """Keep the categories the extractor already returned (one model call per receipt). Only items
    it left without a valid category — or items added by validation — go to the categoriser."""
    draft = ReceiptDraft.model_validate(state["draft"])
    warnings = list(state.get("warnings", []))
    given = state.get("ai_categories", [])
    known = [given[i] if i < len(given) else None for i in range(len(draft.line_items))]
    missing = [i for i, c in enumerate(known) if c is None]
    for li, cat in zip(draft.line_items, known, strict=True):
        if cat is not None:
            li.category = Category(cat)
    if not missing:
        return {"draft": draft.model_dump(mode="json"), "warnings": warnings}

    todo = [draft.line_items[i] for i in missing]
    try:
        cats = get_receipt_ai().categorize(draft.merchant, [li.description for li in todo])
    except Exception:  # boundary: categorisation failure must not lose the extracted data
        logger.exception("Categorisation failed for receipt %s", state["receipt_id"])
        cats = [Category.OTHER] * len(todo)
        warnings.append("Automatic categorisation failed — please choose categories.")
    if len(cats) != len(todo):
        logger.warning("Categoriser returned %d categories for %d items", len(cats), len(todo))
        cats = [Category.OTHER] * len(todo)
        warnings.append("Automatic categorisation was incomplete — please choose categories.")
    for li, cat in zip(todo, cats, strict=True):
        li.category = cat
    return {"draft": draft.model_dump(mode="json"), "warnings": warnings}


def request_review_node(state: ReceiptState) -> ReceiptState:
    """Persist the draft so the UI can show it. Kept separate from the interrupt node because
    LangGraph re-runs an interrupted node from the top on resume."""
    with session_factory()() as db:
        receipt_service.record_draft(db, state["receipt_id"], ReceiptDraft.model_validate(state["draft"]),
                                     state.get("warnings", []))
    return {}


def human_review_node(state: ReceiptState) -> ReceiptState:
    approved = interrupt({"receipt_id": state["receipt_id"], "draft": state["draft"]})
    return {"confirmed": approved}


def save_node(state: ReceiptState) -> ReceiptState:
    with session_factory()() as db:
        receipt_service.record_confirmed(db, state["receipt_id"], ReceiptConfirm.model_validate(state["confirmed"]))
    return {}


def mark_failed_node(state: ReceiptState) -> ReceiptState:
    with session_factory()() as db:
        receipt_service.record_failure(db, state["receipt_id"], state.get("error", "Unknown error"))
    return {}


def _after_extract(state: ReceiptState) -> str:
    return "mark_failed" if state.get("error") else "validate"


# ------------------------------------------------------------------ graph (singleton)
def build_graph(checkpointer: SqliteSaver) -> CompiledStateGraph:
    g = StateGraph(ReceiptState)
    g.add_node("extract", extract_node)
    g.add_node("validate", validate_node)
    g.add_node("categorize", categorize_node)
    g.add_node("request_review", request_review_node)
    g.add_node("human_review", human_review_node)
    g.add_node("save", save_node)
    g.add_node("mark_failed", mark_failed_node)

    g.add_edge(START, "extract")
    g.add_conditional_edges("extract", _after_extract, {"validate": "validate", "mark_failed": "mark_failed"})
    g.add_edge("validate", "categorize")
    g.add_edge("categorize", "request_review")
    g.add_edge("request_review", "human_review")
    g.add_edge("human_review", "save")
    g.add_edge("save", END)
    g.add_edge("mark_failed", END)
    return g.compile(checkpointer=checkpointer)


_graph: CompiledStateGraph | None = None
_checkpoint_conn: sqlite3.Connection | None = None


def get_graph() -> CompiledStateGraph:
    global _graph, _checkpoint_conn
    if _graph is None:
        path = get_settings().checkpoint_db_path
        path.parent.mkdir(parents=True, exist_ok=True)
        _checkpoint_conn = sqlite3.connect(path, check_same_thread=False)
        _graph = build_graph(SqliteSaver(_checkpoint_conn))
    return _graph


def close_graph() -> None:
    global _graph, _checkpoint_conn
    if _checkpoint_conn is not None:
        _checkpoint_conn.close()
    _graph, _checkpoint_conn = None, None


def _config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def start_pipeline(receipt_id: int, thread_id: str, image_path: str, mime_type: str) -> None:
    """Run until the human-review pause (or failure). Called from a background task.
    `image_path`: the receipt's storage key (app/storage.py)."""
    get_graph().invoke(
        {"receipt_id": receipt_id, "image_path": image_path, "mime_type": mime_type},
        _config(thread_id),
    )


def is_waiting_for_review(thread_id: str) -> bool:
    snapshot = get_graph().get_state(_config(thread_id))
    return bool(snapshot.next) and "human_review" in snapshot.next


def resume_pipeline(thread_id: str, approved: ReceiptConfirm) -> None:
    """Hand the user-approved data to the paused graph; it continues to `save`."""
    get_graph().invoke(Command(resume=approved.model_dump(mode="json")), _config(thread_id))
