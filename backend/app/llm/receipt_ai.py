"""The two AI capabilities the pipeline needs, behind one interface.

`LLMReceiptAI` works with any provider from the factory. `MockReceiptAI` needs no model at
all — use LLM_PROVIDER=mock to run the whole app and test suite offline.
"""
import base64
import logging
from datetime import date
from typing import Protocol

from langchain_core.messages import HumanMessage, SystemMessage

from app.config import get_settings
from app.llm import prompts
from app.llm.factory import get_chat_model
from app.schemas import CategorizedItems, Category, ExtractedItem, ExtractedReceipt

logger = logging.getLogger(__name__)


class ReceiptAI(Protocol):
    def extract(self, image_bytes: bytes, mime_type: str) -> ExtractedReceipt: ...
    def categorize(self, merchant: str, item_descriptions: list[str]) -> list[Category]: ...


class LLMReceiptAI:
    def extract(self, image_bytes: bytes, mime_type: str) -> ExtractedReceipt:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        message = HumanMessage(content=[
            {"type": "text", "text": prompts.EXTRACT_USER},
            {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
        ])
        model = get_chat_model().with_structured_output(ExtractedReceipt)
        result = model.invoke([SystemMessage(prompts.EXTRACT_SYSTEM), message])
        return ExtractedReceipt.model_validate(result)

    def categorize(self, merchant: str, item_descriptions: list[str]) -> list[Category]:
        if not item_descriptions:
            return []
        s = get_settings()
        model = get_chat_model(s.llm_text_model or None).with_structured_output(CategorizedItems)
        result = CategorizedItems.model_validate(model.invoke([
            SystemMessage(prompts.CATEGORIZE_SYSTEM),
            HumanMessage(prompts.categorize_user(merchant, item_descriptions)),
        ]))
        # Never trust the model to return every index exactly once; default the gaps to Other.
        by_index = {c.index: c.category for c in result.items if 0 <= c.index < len(item_descriptions)}
        missing = len(item_descriptions) - len(by_index)
        if missing:
            logger.warning("Categoriser skipped %d item(s); defaulting them to Other", missing)
        return [by_index.get(i, Category.OTHER) for i in range(len(item_descriptions))]


_KEYWORDS: list[tuple[tuple[str, ...], Category]] = [
    (("airline", "airfare", "flight", "baggage"), Category.AIRFARE),
    (("hotel", "motel", "lodging"), Category.LODGING),
    (("fuel", "unleaded", "diesel", "gas"), Category.GAS),
    (("uber", "lyft", "parking", "toll", "metro"), Category.TRANSPORTATION),
    (("burger", "pizza", "coffee", "latte", "meal", "sandwich"), Category.DINING),
    (("shampoo", "toothpaste", "soap"), Category.PERSONAL_CARE),
    (("paper towel", "detergent", "trash bag"), Category.HOUSEHOLD),
    (("milk", "bread", "eggs", "banana", "rice", "apple", "chicken"), Category.GROCERIES),
]


class MockReceiptAI:
    """Deterministic stand-in for development and tests. Returns a plausible grocery receipt."""

    def extract(self, image_bytes: bytes, mime_type: str) -> ExtractedReceipt:
        return ExtractedReceipt(
            merchant="Mock Mart",
            date=date.today().isoformat(),
            subtotal=10.47,
            tax=0.84,
            tip=None,
            total=11.31,
            items=[
                ExtractedItem(description="Milk 1 gal", amount=3.49, category="Groceries"),
                ExtractedItem(description="Bread", amount=2.99, category="Groceries"),
                ExtractedItem(description="Shampoo", amount=3.99, category="Personal Care"),
            ],
        )

    def categorize(self, merchant: str, item_descriptions: list[str]) -> list[Category]:
        out = []
        for desc in item_descriptions:
            low = desc.lower()
            out.append(next((cat for words, cat in _KEYWORDS if any(w in low for w in words)), Category.OTHER))
        return out


_instance: ReceiptAI | None = None


def get_receipt_ai() -> ReceiptAI:
    global _instance
    if _instance is None:
        _instance = MockReceiptAI() if get_settings().llm_provider == "mock" else LLMReceiptAI()
    return _instance


def set_receipt_ai(ai: ReceiptAI | None) -> None:
    """Override the implementation (tests, evaluation script)."""
    global _instance
    _instance = ai
