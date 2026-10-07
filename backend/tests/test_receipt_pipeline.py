"""Receipt reading performance changes: one AI call per receipt, smaller images for the model,
and the one-at-a-time reading queue (including resuming after a restart)."""
import io
import time
from datetime import date

from fastapi.testclient import TestClient
from PIL import Image, UnidentifiedImageError

from app.images import prepare_for_model
from app.llm import receipt_ai
from app.schemas import Category, ExtractedItem, ExtractedReceipt
from tests.conftest import make_user, upload


class _CountingAI:
    """Extractor that returns the given categories; counts calls to the categoriser."""

    def __init__(self, categories: list[str | None]) -> None:
        self.categories = categories
        self.extract_calls = 0
        self.categorize_calls: list[list[str]] = []
        self.image_sizes: list[tuple[int, int]] = []

    def extract(self, image_bytes: bytes, mime_type: str) -> ExtractedReceipt:
        self.extract_calls += 1
        try:
            self.image_sizes.append(Image.open(io.BytesIO(image_bytes)).size)
        except UnidentifiedImageError:
            self.image_sizes.append((0, 0))  # FAKE_JPEG isn't a decodable image; that's fine
        names = ["Milk", "Shampoo", "Mystery"]
        return ExtractedReceipt(
            merchant="Test Mart", date=date.today().isoformat(), subtotal=6.0, tax=0, tip=None, total=6.0,
            items=[ExtractedItem(description=n, amount=2.0, category=c) for n, c in zip(names, self.categories)],
        )

    def categorize(self, merchant: str, item_descriptions: list[str]) -> list[Category]:
        self.categorize_calls.append(item_descriptions)
        return [Category.HOUSEHOLD] * len(item_descriptions)


def _categories(client: TestClient, h: dict, rid: int) -> list[str]:
    r = client.get(f"/api/receipts/{rid}", headers=h).json()
    assert r["status"] == "needs_review", r
    return [li["category"] for li in r["draft"]["line_items"]]


def test_categories_come_from_the_single_extract_call(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    ai = _CountingAI(["Groceries", "personal care", "Other"])  # case-insensitive
    receipt_ai.set_receipt_ai(ai)
    rid = upload(client, h)["receipt_id"]
    assert _categories(client, h, rid) == ["Groceries", "Personal Care", "Other"]
    assert ai.extract_calls == 1 and ai.categorize_calls == []  # no second model call


def test_only_items_without_a_valid_category_go_to_the_categoriser(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    ai = _CountingAI(["Groceries", None, "Snacks"])  # missing + not a known category
    receipt_ai.set_receipt_ai(ai)
    rid = upload(client, h)["receipt_id"]
    assert _categories(client, h, rid) == ["Groceries", "Household", "Household"]
    assert ai.categorize_calls == [["Shampoo", "Mystery"]]


def test_model_gets_a_downscaled_upright_copy(client: TestClient, admin_headers: dict) -> None:
    big = io.BytesIO()
    Image.new("RGB", (4000, 3000), "white").save(big, format="JPEG")
    small, mime = prepare_for_model(big.getvalue(), "image/jpeg")
    assert mime == "image/jpeg" and max(Image.open(io.BytesIO(small)).size) == 1600
    assert len(small) < len(big.getvalue())

    tiny = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(tiny, format="PNG")
    assert Image.open(io.BytesIO(prepare_for_model(tiny.getvalue(), "image/png")[0])).size == (800, 600)  # never enlarged
    assert prepare_for_model(b"not an image", "image/jpeg") == (b"not an image", "image/jpeg")  # fallback

    # end to end: the stored original is untouched, the model sees the small copy
    _, h = make_user(client, admin_headers, "u@x.com")
    ai = _CountingAI(["Groceries", "Groceries", "Groceries"])
    receipt_ai.set_receipt_ai(ai)
    r = client.post("/api/receipts", headers=h, files={"file": ("r.jpg", io.BytesIO(big.getvalue()), "image/jpeg")})
    assert r.status_code == 202
    assert ai.image_sizes == [(1600, 1200)]
    img = client.get(f"/api/receipts/{r.json()['receipt_id']}/image", headers=h)
    assert img.status_code == 200 and Image.open(io.BytesIO(img.content)).size == (4000, 3000)


def test_restart_resumes_unfinished_receipts_instead_of_failing_them(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory
    from app.models import Receipt, ReceiptStatus
    from app.services import receipt_queue

    _, h = make_user(client, admin_headers, "u@x.com")
    rid = upload(client, h)["receipt_id"]
    with session_factory()() as db:  # simulate a crash mid-read
        r = db.get(Receipt, rid)
        r.status, old_thread = ReceiptStatus.PROCESSING, r.pipeline_thread_id
        db.commit()
    assert receipt_queue.requeue_unfinished() == 1
    body = client.get(f"/api/receipts/{rid}", headers=h).json()
    assert body["status"] == "needs_review"
    with session_factory()() as db:
        assert db.get(Receipt, rid).pipeline_thread_id != old_thread  # fresh run, old checkpoint abandoned


def test_thread_worker_reads_receipts_one_at_a_time_in_order(
    client: TestClient, admin_headers: dict, monkeypatch
) -> None:
    from app import config
    from app.services import receipt_queue, receipt_workflow

    _, h = make_user(client, admin_headers, "u@x.com")
    running, max_running, order = 0, 0, []
    real = receipt_workflow.run_pipeline

    def slow_pipeline(receipt_id: int, thread_id: str, image_path: str) -> None:
        nonlocal running, max_running
        running += 1
        max_running = max(max_running, running)
        time.sleep(0.05)
        order.append(receipt_id)
        real(receipt_id, thread_id, image_path)
        running -= 1

    monkeypatch.setattr(receipt_workflow, "run_pipeline", slow_pipeline)
    monkeypatch.setenv("RECEIPT_QUEUE_MODE", "thread")
    config.get_settings.cache_clear()
    receipt_queue.start()
    try:
        ids = [upload(client, h, b"\xff\xd8\xff\xe0" + bytes([i]) * 64)["receipt_id"] for i in range(4)]
        deadline = time.time() + 10
        while len(order) < 4 and time.time() < deadline:
            time.sleep(0.02)
    finally:
        receipt_queue.stop()
        monkeypatch.setenv("RECEIPT_QUEUE_MODE", "inline")
        config.get_settings.cache_clear()
    assert order == ids and max_running == 1
    assert all(client.get(f"/api/receipts/{i}", headers=h).json()["status"] == "needs_review" for i in ids)


def test_shutdown_leaves_unread_receipts_to_resume(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    """Stopping the server must not fail receipts: the one being read and the queued ones stay
    'processing' and are read again on the next start."""
    import threading

    from app import config
    from app.services import receipt_queue, receipt_workflow

    _, h = make_user(client, admin_headers, "u@x.com")
    release, started = threading.Event(), threading.Event()
    real = receipt_workflow.run_pipeline

    def blocked_pipeline(receipt_id: int, thread_id: str, image_path: str) -> None:
        started.set()
        release.wait(5)  # simulates a slow model; never finishes before "shutdown"

    monkeypatch.setattr(receipt_workflow, "run_pipeline", blocked_pipeline)
    monkeypatch.setenv("RECEIPT_QUEUE_MODE", "thread")
    config.get_settings.cache_clear()
    receipt_queue.start()
    try:
        ids = [upload(client, h, b"\xff\xd8\xff\xe0" + bytes([i]) * 64)["receipt_id"] for i in range(2)]
        assert started.wait(5)
        assert receipt_queue.stop(timeout=0.1) is False  # still reading the first one
    finally:
        release.set()
        receipt_queue.stop(timeout=5)
        monkeypatch.setattr(receipt_workflow, "run_pipeline", real)
        monkeypatch.setenv("RECEIPT_QUEUE_MODE", "inline")
        config.get_settings.cache_clear()
    assert [client.get(f"/api/receipts/{i}", headers=h).json()["status"] for i in ids] == ["processing", "processing"]
    assert receipt_queue.requeue_unfinished() == 2  # next start (inline mode in tests) reads them
    assert [client.get(f"/api/receipts/{i}", headers=h).json()["status"] for i in ids] == ["needs_review", "needs_review"]
