"""Measure extraction accuracy of the CURRENTLY CONFIGURED provider on your own receipts.

Run it once per provider (change LLM_PROVIDER / LLM_MODEL in .env between runs) and
compare the scores before switching providers in production.

Usage (from the backend folder):
    python -m scripts.eval_providers --images path/to/receipts --labels path/to/labels.json

labels.json maps image file name -> the true values you read off the paper receipt:
    {
      "kroger_1004.jpg": {"date": "2026-10-04", "total": 54.12},
      "shell_1006.jpg":  {"date": "2026-10-06", "total": 41.80}
    }
"""
import argparse
import json
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.config import get_settings
from app.llm.receipt_ai import LLMReceiptAI
from app.money import to_cents

_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


@dataclass
class Result:
    file: str
    date_ok: bool
    total_ok: bool
    seconds: float
    error: str = ""


def evaluate(images: Path, labels: dict[str, dict]) -> list[Result]:
    ai = LLMReceiptAI()
    results: list[Result] = []
    for name, truth in labels.items():
        path = images / name
        mime = _MIME.get(path.suffix.lower())
        if mime is None or not path.is_file():
            results.append(Result(name, False, False, 0.0, "missing or unsupported file"))
            continue
        start = time.perf_counter()
        try:
            got = ai.extract(path.read_bytes(), mime)
        except Exception as exc:  # report every failure type, keep evaluating the rest
            results.append(Result(name, False, False, time.perf_counter() - start, f"{type(exc).__name__}: {exc}"[:200]))
            continue
        elapsed = time.perf_counter() - start
        date_ok = got.date is not None and got.date == date.fromisoformat(truth["date"]).isoformat()
        total_ok = got.total is not None and to_cents(got.total) == to_cents(truth["total"])
        results.append(Result(name, date_ok, total_ok, elapsed))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    args = parser.parse_args()

    s = get_settings()
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    results = evaluate(args.images, labels)

    print(f"\nProvider: {s.llm_provider}   Model: {s.llm_model}   Receipts: {len(results)}\n")
    for r in results:
        flag = "ERR " + r.error if r.error else f"date={'OK' if r.date_ok else 'X '} total={'OK' if r.total_ok else 'X '}"
        print(f"  {r.file:<40} {r.seconds:6.1f}s  {flag}")
    n = len(results) or 1
    print(f"\n  Date accuracy : {sum(r.date_ok for r in results) / n:.0%}")
    print(f"  Total accuracy: {sum(r.total_ok for r in results) / n:.0%}")
    print(f"  Avg seconds   : {sum(r.seconds for r in results) / n:.1f}\n")


if __name__ == "__main__":
    main()
