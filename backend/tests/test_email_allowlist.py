"""EMAIL_ALLOWLIST (demo safety): only listed addresses and exact domains get mail; everyone else is
dropped before the mail server is contacted, and an email with nobody left counts as done."""
import pytest
from fastapi.testclient import TestClient

from app import config, mailer

ALLOW = "owner@hourwisely.com, @acme.com, Bluepeak.example"


@pytest.fixture()
def smtp(monkeypatch: pytest.MonkeyPatch):
    """Email configured with the allowlist; what reaches the mail server is captured."""
    sent: list[dict] = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs) -> None: ...
        def __enter__(self): return self
        def __exit__(self, *exc) -> None: ...
        def starttls(self, **kwargs) -> None: ...
        def login(self, *args) -> None: ...
        def send_message(self, msg, to_addrs=None) -> None:
            sent.append({"msg": msg, "to_addrs": list(to_addrs)})

    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "hourwise@example.com")
    monkeypatch.setenv("SMTP_USERNAME", "")
    monkeypatch.setenv("EMAIL_ALLOWLIST", ALLOW)
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)
    config.get_settings.cache_clear()
    yield sent
    config.get_settings.cache_clear()


@pytest.mark.parametrize("recipient", ["owner@hourwisely.com", "OWNER@HourWisely.com", "Owner <owner@hourwisely.com>",
                                       "pat@acme.com", "Pat@ACME.COM", "anyone@bluepeak.example"])
def test_listed_addresses_and_domains_are_allowed(recipient: str) -> None:
    rules = mailer.Allowlist(frozenset({"owner@hourwisely.com"}), frozenset({"acme.com", "bluepeak.example"}))
    assert mailer.is_allowed(recipient, rules)


@pytest.mark.parametrize("recipient", ["pat@notacme.com", "pat@acme.com.evil", "pat@sub.acme.com", "acme.com",
                                       "other@hourwisely.com", "x@acme.com@evil.com", "", "pat@acme.com, x@evil.com"])
def test_lookalikes_and_other_recipients_are_not(recipient: str) -> None:
    rules = mailer.Allowlist(frozenset({"owner@hourwisely.com"}), frozenset({"acme.com", "bluepeak.example"}))
    assert not mailer.is_allowed(recipient, rules)


def test_the_setting_is_parsed_with_getaddresses_ignoring_case(smtp: list[dict]) -> None:
    rules = mailer.allowlist()
    assert rules.addresses == {"owner@hourwisely.com"} and rules.domains == {"acme.com", "bluepeak.example"}


def test_to_cc_and_bcc_are_all_filtered(smtp: list[dict], caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO", logger="app.mailer"):
        mailer.send(["pat@acme.com", "real.person@gmail.com"], "Invoice", "Body",
                    cc=["owner@hourwisely.com", "pat@notacme.com"], bcc=["boss@acme.com.evil", "x@bluepeak.example"])
    [mail] = smtp
    assert mail["to_addrs"] == ["pat@acme.com", "owner@hourwisely.com", "x@bluepeak.example"]
    assert (mail["msg"]["To"], mail["msg"]["Cc"]) == ("pat@acme.com", "owner@hourwisely.com")
    assert "gmail" not in mail["msg"].as_string()
    assert "suppressed 3 of 6 recipient(s)" in caplog.text and "gmail" not in caplog.text  # counts, not addresses


def test_nobody_left_means_nothing_is_sent(smtp: list[dict]) -> None:
    mailer.send(["real.person@gmail.com"], "Timesheet reminder", "Body", cc=["pat@notacme.com"])
    assert smtp == []  # the mail server was never contacted


def test_a_blank_allowlist_filters_nothing(smtp: list[dict], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMAIL_ALLOWLIST", "")
    config.get_settings.cache_clear()
    mailer.send(["real.person@gmail.com"], "Hello", "Body")
    assert smtp[0]["to_addrs"] == ["real.person@gmail.com"]


def test_a_fully_suppressed_email_is_done_and_never_retried(client: TestClient, smtp: list[dict]) -> None:
    from app.db import session_factory
    from app.models import OutboxStatus, OutgoingEmail
    from app.services import email_outbox

    email_id = email_outbox.queue(["real.person@gmail.com"], "Reminder", "Body", "admin_alert", company_id=None)
    assert email_outbox.deliver(email_id) is True
    with session_factory()() as db:
        email = db.get(OutgoingEmail, email_id)
        assert (email.status, email.attempts, email.last_error) == (OutboxStatus.SENT, 1, "")
    assert email_outbox.deliver_due() == 0 and smtp == []


@pytest.mark.parametrize(("setting", "upgraded"), [("true", True), ("false", False)])
def test_starttls_is_skipped_only_when_switched_off(monkeypatch: pytest.MonkeyPatch, setting: str, upgraded: bool) -> None:
    """SMTP_STARTTLS=false is for a local mail catcher (Mailpit in compose); real SMTP keeps encryption."""
    calls: list[str] = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs) -> None: ...
        def __enter__(self): return self
        def __exit__(self, *exc) -> None: ...
        def starttls(self, **kwargs) -> None: calls.append("starttls")
        def login(self, *args) -> None: ...
        def send_message(self, msg, to_addrs=None) -> None: calls.append("sent")

    for name, value in {"SMTP_HOST": "mailpit", "SMTP_FROM": "hw@example.com", "SMTP_USERNAME": "",
                        "SMTP_USE_SSL": "false", "SMTP_STARTTLS": setting, "EMAIL_ALLOWLIST": ""}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    config.get_settings.cache_clear()
    try:
        mailer.send(["a@example.com"], "Hi", "Body")
    finally:
        config.get_settings.cache_clear()
    assert calls == (["starttls", "sent"] if upgraded else ["sent"])
