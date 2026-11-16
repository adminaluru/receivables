"""Output checks before a person ever sees a proposal (P6-17 item 3, built in P6-01b). The same
checks run again on a person's edit and when a proposal is accepted.

    * length limits;
    * banned content: for every agent, and more per agent (no discounts, legal threats or internal
      figures such as pay rates or margins in anything a client reads);
    * no email address in the text: recipients are chosen by contact id only;
    * no template blank left in ("[Your Name]", "[Insert date]"): a narrow pattern, see _BLANK;
    * no other client's name in an email to a client.
Recipients and records are checked in services/proposals.py (known contacts of that client; only
records this run read).
"""
import re
from collections.abc import Iterable

SUBJECT_MAX = 150
EMAIL_BODY_MAX = 4000
FLAG_BODY_MAX = 1000

# Words never allowed in anything a client reads, whichever agent wrote it.
_CLIENT_BANNED = (
    r"discount", r"waive", r"write[- ]?off", r"legal action", r"lawsuit", r"attorney", r"lawyer", r"court",
    r"\bsue\b", r"collection agency", r"collections agency", r"credit (bureau|report)",
    r"pay rate", r"salary", r"wage", r"margin", r"mark-?up",
)
# More per agent, by agent name (P6-17: e.g. no threats in collections). Grows with each agent.
BANNED_BY_AGENT: dict[str, tuple[str, ...]] = {
    "collections": (r"final notice", r"last chance", r"or else"),
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# A template blank a model left in, e.g. "[Your Name]", "[Insert date]", "[Client Name]", "[Signature]".
# Narrow on purpose: only square brackets that start with "your", "insert" or "enter", or that hold a
# name, signature, sender or recipient blank. "[sic]", "[External]", "[Contoso Health]" or "[PDF]" pass.
_BLANK = re.compile(r"\[\s*(?:(?:your|insert|enter)\b[^\]\n]{0,40}|(?:[a-z']+\s+){0,2}name|signature|sender|"
                    r"recipient)\s*\]", re.IGNORECASE)


class OutputCheckFailed(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def problems(agent: str, *, subject: str, body: str, to_client: bool,
             other_party_names: Iterable[str] = ()) -> list[str]:
    """Everything wrong with this text, in plain words. Empty = it passes."""
    out = []
    if to_client and not subject.strip():
        out.append("An email needs a subject")
    if len(subject) > SUBJECT_MAX:
        out.append(f"The subject is longer than {SUBJECT_MAX} characters")
    limit = EMAIL_BODY_MAX if to_client else FLAG_BODY_MAX
    if not body.strip():
        out.append("The text is empty")
    if len(body) > limit:
        out.append(f"The text is longer than {limit} characters")
    text = f"{subject}\n{body}"
    banned = (*(_CLIENT_BANNED if to_client else ()), *BANNED_BY_AGENT.get(agent, ()))
    for pattern in banned:
        m = re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE)  # whole words: "court" never matches "courtesy"
        if m:
            out.append(f"Not allowed in this message: {m.group(0)!r}")
    if _EMAIL.search(text):
        out.append("The text contains an email address: recipients are chosen from the client's contacts only")
    blank = _BLANK.search(text)
    if blank:
        out.append(f"The text has an unfilled template blank: {blank.group(0)!r} (the app signs every email itself)")
    if to_client:
        for name in other_party_names:
            if len(name) >= 3 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
                out.append(f"The text names another client ({name})")
    return out


def check(agent: str, **kw) -> None:
    found = problems(agent, **kw)
    if found:
        raise OutputCheckFailed(found)
