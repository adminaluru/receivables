"""The product's name, in ONE place for the backend (emails, API title). The frontend has its own
copy in frontend/src/brand.ts; renaming the product means changing both lines."""

PRODUCT_NAME = "Hourwisely"


def sender_name(company_sender: str | None = None) -> str:
    """The display name on outgoing email: "<company sender name> via <product>", e.g.
    "Kalven Technologies via Hourwisely". Until companies have their own sender name (multi-company
    phase), emails go out as the product name alone."""
    company_sender = (company_sender or "").strip()
    return f"{company_sender} via {PRODUCT_NAME}" if company_sender else PRODUCT_NAME
