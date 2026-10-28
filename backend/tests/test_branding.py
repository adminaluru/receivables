"""The product name lives in one place (app/branding.py); the email sender name is built from it."""
from app.branding import PRODUCT_NAME, sender_name


def test_sender_name_is_the_company_via_the_product() -> None:
    assert sender_name("Kalven Technologies") == f"Kalven Technologies via {PRODUCT_NAME}"
    assert sender_name("  ") == PRODUCT_NAME
    assert sender_name() == PRODUCT_NAME
