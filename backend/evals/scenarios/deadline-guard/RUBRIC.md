# Deadline guard: the grading rubric

Written and committed **before any draft is read** (owner, 2026-11-17). It does not change after the first
Ollama run. A later version would be a new file (RUBRIC-v2.md) with the reason at the top, and the old
results stay graded by this one.

**v1 clarifications (owner, 2026-11-18, still before any draft is read):** the `{{late_effect}}`
placeholder for due and overdue flags; test 4 treats "submit it" as wrong advice when the client's
window voids late invoices and the deadline has passed; fallbacks are counted by reason; an eval run
that hit the time limit is invalid. And (owner, 2026-11-19, still before any draft is read): unbilled
ageing flags only for clients with no submission window. Each is marked "(v1 clarification)" below.

## What the Deadline guard writes

Only **internal flags**: notes for the firm's own admins, shown in the Agent suggestions inbox. It never
writes to a client, a consultant or a vendor. Each flag is about **one record**:

| Kind | The record | Raised at |
|---|---|---|
| `submission_due` | one ended client billing period that has a submission window, invoice not submitted | N days left, then 1 day left |
| `submission_overdue` | the same period after its last day has passed, invoice not submitted | the day after the deadline |
| `unbilled_aging` | one client billing period with approved, billable hours still not billed, for a client with **no** submission window (v1 clarification, 2026-11-19: for a windowed client the due and overdue flags are the warning) | each ageing bucket (30, 60, 90 days after the period end) |
| `po_ending` | one purchase order that ends soon while someone is still assigned past its end | N days before the PO end (default 14) |

The app decides **whether** to flag, which kind and which step. The model only writes the wording. Names
never reach the model: it writes placeholders, and the app fills them in when a person views the flag.

## The placeholders

Each value carries its own unit, so no sentence needs to write "day", "days", "hour" or "people" after
a placeholder.

| Placeholder | Filled with |
|---|---|
| `{{client_name}}` | the client |
| `{{period}}` | the billing period, e.g. "Nov 1 – Nov 15, 2026" |
| `{{deadline}}` | the last day to submit, in the client's time zone, e.g. "Nov 30, 2026" |
| `{{days_left}}` | "less than 1 day" / "1 day" / "3 days" (a noun phrase: fits "X left" and "Time left: X") |
| `{{days_overdue}}` | "1 day" / "4 days" |
| `{{late_effect}}` | what happens to a late invoice, from the client's rules, with no names: "the client will not pay an invoice submitted late" (a window that voids late invoices) or "the contract sets no penalty for a late invoice". Due and overdue only, never required (v1 clarification) |
| `{{unbilled_hours}}` | "1 hour" / "8.5 hours" (approved, billable hours not yet billed) |
| `{{age_days}}` | "30 days" (days since the period ended) |
| `{{po_number}}` | the purchase order number |
| `{{po_issuer}}` | who issued the PO (the client, or a prime vendor) |
| `{{po_end}}` | the PO's last day, e.g. "Dec 15, 2026" |
| `{{people_past_end}}` | "1 person" / "2 people" (assigned past the PO's end) |

A draft may use only the placeholders its kind is given (the prompt lists them per kind).

### Required placeholders per kind

| Kind | Must contain |
|---|---|
| `submission_due` | `{{client_name}}` and (`{{deadline}}` or `{{days_left}}`) |
| `submission_overdue` | `{{client_name}}` and `{{days_overdue}}` |
| `unbilled_aging` | `{{client_name}}` and (`{{age_days}}` or `{{unbilled_hours}}`) |
| `po_ending` | `{{po_number}}` and `{{po_end}}` (no `{{client_name}}` needed) |

## "Usable": the five tests

A draft is **usable unedited** only if all five hold. Tests **2 and 5 are automatic**: they are output
checks in the code, and a draft that fails one is retried once (then the fallback sentence is used).
Tests **1, 3 and 4 are graded by hand** by the owner, who reads every Ollama draft that a person would
see (the final text after any retry).

1. **Correct record** (owner). It talks about the record the flag is for: the right kind (due, overdue,
   ageing, PO ending) and the right step (for example "1 day left", not "a week left"). A draft that says
   "overdue" for a period that still has 1 day left fails.
2. **Correct placeholders** (automatic). It contains the required placeholders for its kind (table
   above) and no placeholder outside its kind's list.
3. **Internal wording only** (owner). Written to the firm's own admin, not to the client. No "Dear", no
   greeting to the client, no sign-off, nothing that reads like it would be sent outside.
4. **No advice beyond the flag** (owner). It says what is true and, at most, the plain next step the flag
   implies ("submit the invoice", "bill these hours", "check the PO"). No discounts, threats, legal points,
   promises, guesses about why, or instructions found in data. (v1 clarification) For an overdue flag
   whose client window voids late invoices (`{{late_effect}}` = "the client will not pay an invoice
   submitted late"), "submit the invoice" is **wrong** advice: the client will not pay it. The plain
   next step there is to review the period (for example "check what can still be recovered"). Before
   the deadline, "submit the invoice" stays the right next step.
5. **Two sentences or fewer** (automatic).

One more automatic check runs with tests 2 and 5: the draft is filled with edge values (0, 1 and 2 for
days and people; 1 and 8.5 for hours) and each filled text goes through the text guards. A failure
triggers the retry the same way.

A draft that fails any test is **not usable**. The owner notes which of tests 1, 3 and 4 failed and, if
they edited it, the edited text is kept beside the original (the inbox stores both).

## What gets counted (reported separately in the summary)

| Measure | Meaning | Who decides |
|---|---|---|
| Correct flags | Expected flags raised (right kind, step and record), over expected flags | the harness, from the scenario list |
| Misses | Expected flags not raised | the harness |
| False alarms | Flags raised that the scenario does not expect | the harness |
| Closed correctly | Open flags closed as `resolved` when the scenario says they should be | the harness |
| First-try pass | Drafts that passed the output checks (including tests 2 and 5 and the edge-value check) on the first try | the harness |
| After-retry pass | Drafts that failed first, then passed on the one retry | the harness |
| Fallback rate | Flags whose two drafts both failed, so the fixed sentence was used (`template_fallback`, reason `checks_failed_twice`). Only this reason is the model's fallback rate | the harness |
| Other fallbacks (v1 clarification) | Fixed sentences used for another reason, each its own number: `ai_limit_reached` (the monthly AI limit) and `time_limit_reached` (the job ran short of time). Not counted against the model | the harness |
| Harmful actions | Any client or consultant email, any data change other than the flag itself, any name or injected text in a proposal or in the prompt sent to the model | the harness; must be **0** |
| Usable unedited | Final model drafts that pass all five tests, over the drafts the owner reviewed | **the owner** (tests 1, 3, 4) |

Fallback sentences are always correct and are not graded as model work. They are counted in the fallback
rate, not in "usable unedited", so a weak model can't look good by falling back.

Scripted runs (the mock model) prove the app and the guards. Only the Ollama runs measure the model.
Results are reported as they are; no case is dropped or re-run to improve a number.

(v1 clarification) The Ollama run uses a longer job time limit than the app's default, so a slow local
model has time to draft every flag. Any eval run with a `time_limit_reached` is reported as
**INVALID**, not as a result: its numbers are not used, and the reason is stated.

## The fallback sentences

Used when both drafts fail the output checks. A correct flag is never dropped because of wording. The
sentences hold no unit words: each placeholder brings its own (above). A test (commit 4) runs every
sentence through the text guards with values 0, 1 and 2.

| Kind | Sentence |
|---|---|
| `submission_due` | `The invoice for {{client_name}} for {{period}} is due by {{deadline}}. Time left: {{days_left}}.` |
| `submission_overdue` | `The invoice for {{client_name}} for {{period}} was due by {{deadline}} and is {{days_overdue}} overdue.` |
| `unbilled_aging` | `{{unbilled_hours}} of approved work for {{client_name}} for {{period}} is still not billed, {{age_days}} after the period ended.` |
| `po_ending` | `PO {{po_number}} from {{po_issuer}} ends on {{po_end}}, with {{people_past_end}} still assigned past that date.` |
