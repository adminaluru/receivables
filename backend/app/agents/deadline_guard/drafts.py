"""What each Deadline guard flag may say: its placeholders, the ones it must contain, and its fallback
sentence. Exactly as in evals/scenarios/deadline-guard/RUBRIC.md (committed before any draft was read).

Every placeholder carries its own unit ("1 day", "8.5 hours", "2 people"), so no text, the fallback
sentences included, writes a unit word after one.
"""
from app.agents.core.drafting import CODE, DATE, DAYS, DAYS_LEFT, HOURS, NAME, PEOPLE, PERIOD, DraftSpec

# {{late_effect}}: what the client's rules say happens to a late invoice (missed_window_effect), with no
# names. Due and overdue flags only, never required (RUBRIC.md, v1 clarification).
LATE_EFFECTS = {"void": "the client will not pay an invoice submitted late",
                "none": "the contract sets no penalty for a late invoice"}
LATE_EFFECT = tuple(LATE_EFFECTS.values())

SUBMISSION_DUE = DraftSpec(
    kind="submission_due",
    samples={"client_name": NAME, "period": PERIOD, "deadline": DATE, "days_left": DAYS_LEFT,
             "late_effect": LATE_EFFECT},
    required=(frozenset({"client_name"}), frozenset({"deadline", "days_left"})),
    fallback="The invoice for {{client_name}} for {{period}} is due by {{deadline}}. Time left: {{days_left}}.",
)
SUBMISSION_OVERDUE = DraftSpec(
    kind="submission_overdue",
    samples={"client_name": NAME, "period": PERIOD, "deadline": DATE, "days_overdue": DAYS,
             "late_effect": LATE_EFFECT},
    required=(frozenset({"client_name"}), frozenset({"days_overdue"})),
    fallback="The invoice for {{client_name}} for {{period}} was due by {{deadline}} and is {{days_overdue}} overdue.",
)
UNBILLED_AGING = DraftSpec(
    kind="unbilled_aging",
    samples={"client_name": NAME, "period": PERIOD, "unbilled_hours": HOURS, "age_days": DAYS},
    required=(frozenset({"client_name"}), frozenset({"age_days", "unbilled_hours"})),
    fallback=("{{unbilled_hours}} of approved work for {{client_name}} for {{period}} is still not billed, "
              "{{age_days}} after the period ended."),
)
PO_ENDING = DraftSpec(
    kind="po_ending",
    samples={"po_number": CODE, "po_issuer": NAME, "po_end": DATE, "people_past_end": PEOPLE, "client_name": NAME},
    required=(frozenset({"po_number"}), frozenset({"po_end"})),
    fallback="PO {{po_number}} from {{po_issuer}} ends on {{po_end}}, with {{people_past_end}} still assigned past that date.",
)

SPECS = {s.kind: s for s in (SUBMISSION_DUE, SUBMISSION_OVERDUE, UNBILLED_AGING, PO_ENDING)}
