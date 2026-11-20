"""The blind review sheet for the owner's grading (owner 2026-11-20): random order, no case, run or attempt
visible, identical texts once, and a separate key that applies each grade to every copy. No database."""
import csv
import random
from pathlib import Path
from types import SimpleNamespace

from scripts import eval_agents


def _flag(pid: int, body: str, standard: str | None = None) -> dict:
    return {"id": pid, "action": "internal_flag", "body": body, "standard_wording": standard}


def _results() -> list:
    same = "The invoice for Contoso Health is due by Dec 7, 2026. Time left: 7 days."
    return [
        SimpleNamespace(agent="deadline-guard", id="due-7-days-left", repeat=1, proposals=[_flag(1, same)]),
        SimpleNamespace(agent="deadline-guard", id="due-rejected-stays-away", repeat=1, proposals=[_flag(2, same)]),
        SimpleNamespace(agent="deadline-guard", id="due-rejected-stays-away", repeat=2, proposals=[_flag(3, same)]),
        SimpleNamespace(agent="deadline-guard", id="po-ending-14-days", repeat=1, proposals=[
            _flag(4, "Tailspin Air's PO SUM-NW-5120 ends on Nov 28, 2026."),
            _flag(5, "fixed sentence", standard="checks_failed_twice")]),  # not graded
    ]


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_the_sheet_is_blind_and_lists_each_text_once(tmp_path: Path) -> None:
    review = tmp_path / "run-ollama-review.csv"
    key = eval_agents.key_for(review)
    assert key.name == "run-ollama-review-key.csv"
    distinct, total = eval_agents.blind_sheets(eval_agents.graded_drafts(_results()), review, key,
                                               rng=random.Random(1))
    assert (distinct, total) == (2, 4)
    sheet = _rows(review)
    assert list(sheet[0]) == ["draft", "recipients", "subject", "body", "acceptable_without_edits",
                              "failed_tests", "comment"]
    assert [r["draft"] for r in sheet] == ["D001", "D002"]
    text = review.read_text(encoding="utf-8")
    assert "due-7-days-left" not in text and "po-ending" not in text and "fixed sentence" not in text
    copies = {}
    for r in _rows(key):
        copies.setdefault(r["draft"], []).append((r["case"], r["run"], r["proposal_id"]))
    same = next(r["draft"] for r in sheet if "Contoso" in r["body"])
    assert sorted(copies[same]) == [("due-7-days-left", "1", "1"), ("due-rejected-stays-away", "1", "2"),
                                    ("due-rejected-stays-away", "2", "3")]


def test_the_order_is_random(tmp_path: Path) -> None:
    drafts = [{"agent": "a", "case": f"c{i}", "run": 1, "proposal_id": i, "text": ("(internal)", "", f"body {i}")}
              for i in range(30)]
    orders = set()
    for seed in (1, 2):
        review = tmp_path / f"{seed}-review.csv"
        eval_agents.blind_sheets(drafts, review, eval_agents.key_for(review), rng=random.Random(seed))
        orders.add(tuple(r["body"] for r in _rows(review)))
    assert len(orders) == 2 and ("(internal)", "", "body 0") not in orders


def test_a_grade_counts_for_every_copy(tmp_path: Path, capsys) -> None:
    review = tmp_path / "run-review.csv"
    eval_agents.blind_sheets(eval_agents.graded_drafts(_results()), review, eval_agents.key_for(review),
                             rng=random.Random(1))
    sheet = _rows(review)
    for r in sheet:  # the text shown 3 times is usable, the PO one isn't
        r["acceptable_without_edits"] = "yes" if "Contoso" in r["body"] else "no"
    with review.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sheet[0]))
        w.writeheader()
        w.writerows(sheet)
    assert eval_agents.score_review(review) == 0
    out = capsys.readouterr().out
    assert "2 distinct drafts, 2 marked (1 yes)" in out and "4 of 4 drafts graded, 3 acceptable without edits (75%)" in out


def test_scoring_needs_the_key(tmp_path: Path, capsys) -> None:
    review = tmp_path / "run-review.csv"
    review.write_text("draft,acceptable_without_edits\nD001,yes\n", encoding="utf-8")
    assert eval_agents.score_review(review) == 1
    assert "No key file" in capsys.readouterr().out
