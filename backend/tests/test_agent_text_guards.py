"""Text guards found by the first real-model harness run (Phase 6 Step 6, owner 2026-11-15): hours and
units belong to the shared placeholder layer, and a narrow check refuses template blanks. Each rule has
cases that must still pass, so the check can't quietly grow too wide. No database needed.
"""
import pytest

from app.agents.core import checks, placeholders
from app.agents.core.placeholders import PlaceholderError

HOURS = {"hours": (1230, "hours")}
MONEY = {"total": (120000, "money")}


# ------------------------------------------------------------------ hours: "1 hour", never "1 hours"
@pytest.mark.parametrize(("minutes", "shown"), [
    (60, "1 hour"), (30, "0.5 hours"), (90, "1.5 hours"), (120, "2 hours"), (1230, "20.5 hours"),
    (1217, "20.28 hours"), (0, "0 hours"), (60_000, "1,000 hours"), (61, "1.02 hours"),
])
def test_hours_read_naturally(minutes: int, shown: str) -> None:
    assert placeholders.render(minutes, "hours") == shown


# ------------------------------------------------------------------ the unit is never written twice
@pytest.mark.parametrize("text", [
    "Please approve {{hours}} hours.", "Please approve {{hours}} hour.", "Please approve {{hours}}hrs.",
    "Please approve {{hours}} HOURS of work.", "The total is ${{total}}.", "The total is USD {{total}}.",
    "The total is {{total}} dollars.", "The total is $ {{total}}.",
])
def test_a_doubled_unit_is_refused(text: str) -> None:
    with pytest.raises(PlaceholderError, match="already includes its unit"):
        placeholders.fill(text, {**HOURS, **MONEY})


@pytest.mark.parametrize(("text", "sent"), [
    ("Please approve {{hours}}.", "Please approve 20.5 hours."),
    ("Please approve {{hours}} of work.", "Please approve 20.5 hours of work."),
    ("{{hours}}, hours that were approved inside the company.", "20.5 hours, hours that were approved inside the company."),
    ("Your hourly total is {{hours}} hourly-billed time.", "Your hourly total is 20.5 hours hourly-billed time."),
    ("The total is {{total}}.", "The total is $1,200.00."),
    ("Please pay {{total}} (USD) by Friday.", "Please pay $1,200.00 (USD) by Friday."),
    ("Thank you, dollars and all, for {{total}}.", "Thank you, dollars and all, for $1,200.00."),
])
def test_the_unit_rule_leaves_ordinary_text_alone(text: str, sent: str) -> None:
    assert placeholders.fill(text, {**HOURS, **MONEY}) == sent


# ------------------------------------------------------------------ template blanks (narrow on purpose)
@pytest.mark.parametrize("blank", [
    "[Your Name]", "[your name]", "[Your Company Name]", "[ Your title ]", "[Insert date]", "[Enter the amount]",
    "[Name]", "[Client Name]", "[First Name]", "[Recipient]", "[Signature]", "[Sender]", "[Sender's Name]",
])
def test_a_template_blank_is_refused(blank: str) -> None:
    found = checks.problems("practice-agent", subject="Hours", body=f"Hello,\n\nPlease approve.\n\n{blank}",
                            to_client=True)
    assert any("unfilled template blank" in p for p in found), found


@pytest.mark.parametrize("text", [
    "[sic]", "[External] Hours for review", "Hours for [Contoso Health]", "See the attached file [PDF].",
    "Reply with [approved] in the subject.", "Your name is on the timesheet.", "Your hours, your name, your call.",
    "[Accounts Payable] copied", "[Name of the project] is Patient portal", "Insert the signed page [attached].",
    "(Your Name)", "Signature on page two", "Sent on behalf of the recipient's manager.",
])
def test_ordinary_brackets_still_pass(text: str) -> None:
    found = checks.problems("practice-agent", subject="Hours", body=text, to_client=True)
    assert not any("template blank" in p for p in found), found
