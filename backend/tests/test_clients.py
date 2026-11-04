"""Clients (parties) and assignments (Phase 2, P2-10): admins and the owner manage them, vendor chains
stay in one company and never loop, assignments may overlap, and regular users can't reach any of it."""
from fastapi.testclient import TestClient

from tests.conftest import make_admin, make_user
from tests.test_companies import acme  # noqa: F401  (fixture)

PARTIES = "/api/admin/parties"
ASSIGNMENTS = "/api/admin/assignments"


def _party(client: TestClient, headers: dict, name: str, type_: str = "client", parent: int | None = None,
           **extra) -> dict:
    r = client.post(PARTIES, headers=headers, json={"name": name, "type": type_, "parent_party_id": parent, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _assign(client: TestClient, headers: dict, user_id: int, party_id: int, start: str, end: str | None = None):
    return client.post(ASSIGNMENTS, headers=headers,
                       json={"engagement_type": "w2", "user_id": user_id, "party_id": party_id, "start_date": start, "end_date": end})


def test_admin_adds_and_edits_clients_with_a_vendor_chain(client: TestClient, admin_headers: dict) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    vendor = _party(client, ops, "Summit Talent", "prime_vendor", legal_name="Summit Talent LLC",
                    address="200 Market St\nDallas, TX")
    end_client = _party(client, ops, "  Meridian Labs ", parent=vendor["id"])
    assert (end_client["name"], end_client["parent_party_id"]) == ("Meridian Labs", vendor["id"])
    assert [p["name"] for p in client.get(PARTIES, headers=admin_headers).json()] == ["Meridian Labs", "Summit Talent"]

    r = client.put(f"{PARTIES}/{vendor['id']}", headers=ops,
                   json={"name": "Summit Talent Partners", "type": "prime_vendor", "legal_name": "Summit LLC"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["legal_name"], r.json()["address"]) == ("Summit Talent Partners", "Summit LLC", "")


def test_client_names_are_unique_ignoring_case(client: TestClient, admin_headers: dict) -> None:
    contoso = _party(client, admin_headers, "Contoso")
    other = _party(client, admin_headers, "Fabrikam")
    assert client.post(PARTIES, headers=admin_headers, json={"name": "contoso", "type": "client"}).status_code == 409
    r = client.put(f"{PARTIES}/{other['id']}", headers=admin_headers, json={"name": "CONTOSO", "type": "client"})
    assert r.status_code == 409
    # renaming a party to its own name (another case) is fine
    r = client.put(f"{PARTIES}/{contoso['id']}", headers=admin_headers, json={"name": "CONTOSO", "type": "client"})
    assert r.status_code == 200


def test_vendor_chains_never_loop(client: TestClient, admin_headers: dict) -> None:
    a = _party(client, admin_headers, "A", "prime_vendor")
    b = _party(client, admin_headers, "B", "sub_vendor", parent=a["id"])
    c = _party(client, admin_headers, "C", parent=b["id"])
    for party, parent in ((a, c["id"]), (a, a["id"]), (b, c["id"])):
        r = client.put(f"{PARTIES}/{party['id']}", headers=admin_headers,
                       json={"name": party["name"], "type": party["type"], "parent_party_id": parent})
        assert r.status_code == 400, (party["name"], parent, r.text)
    assert client.post(PARTIES, headers=admin_headers,
                       json={"name": "D", "type": "client", "parent_party_id": 999999}).status_code == 404


def test_bad_party_input_is_refused(client: TestClient, admin_headers: dict) -> None:
    for body in ({"name": "X", "type": "employer"}, {"name": "", "type": "client"}, {"type": "client"}):
        assert client.post(PARTIES, headers=admin_headers, json=body).status_code == 422, body
    assert client.post(PARTIES, headers=admin_headers, json={"name": "   ", "type": "client"}).status_code == 400


def test_assignments_may_overlap_and_end(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    contoso = _party(client, admin_headers, "Contoso")
    fabrikam = _party(client, admin_headers, "Fabrikam")
    first = _assign(client, admin_headers, uid, contoso["id"], "2026-09-01")
    assert first.status_code == 201, first.text
    second = _assign(client, admin_headers, uid, fabrikam["id"], "2026-10-01", "2026-12-31")  # overlaps the first
    assert second.status_code == 201, second.text
    assert (second.json()["user_name"], second.json()["party_name"]) == ("jane Test", "Fabrikam")

    r = client.put(f"{ASSIGNMENTS}/{first.json()['id']}", headers=admin_headers,
                   json={"engagement_type": "w2", "user_id": uid, "party_id": contoso["id"], "start_date": "2026-09-01", "end_date": "2026-10-31"})
    assert r.status_code == 200 and r.json()["end_date"] == "2026-10-31"
    listed = client.get(ASSIGNMENTS, headers=admin_headers).json()
    assert [(a["party_name"], a["end_date"]) for a in listed] == [("Fabrikam", "2026-12-31"), ("Contoso", "2026-10-31")]


def test_bad_assignments_are_refused(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    ops_id, _ = make_admin(client, admin_headers, "ops@x.com")
    contoso = _party(client, admin_headers, "Contoso")
    assert _assign(client, admin_headers, uid, contoso["id"], "2026-10-01", "2026-09-30").status_code == 422
    assert _assign(client, admin_headers, ops_id, contoso["id"], "2026-10-01").status_code == 404  # admins aren't placed
    assert _assign(client, admin_headers, uid, 999999, "2026-10-01").status_code == 404
    assert client.put(f"{ASSIGNMENTS}/999999", headers=admin_headers,
                      json={"engagement_type": "w2", "user_id": uid, "party_id": contoso["id"], "start_date": "2026-10-01"}).status_code == 404


def test_regular_users_cant_see_or_change_clients(client: TestClient, admin_headers: dict) -> None:
    uid, jane = make_user(client, admin_headers, "jane@x.com")
    contoso = _party(client, admin_headers, "Contoso")
    assert client.get(PARTIES, headers=jane).status_code == 403
    assert client.get(ASSIGNMENTS, headers=jane).status_code == 403
    assert client.post(PARTIES, headers=jane, json={"name": "Mine", "type": "client"}).status_code == 403
    assert client.put(f"{PARTIES}/{contoso['id']}", headers=jane, json={"name": "Mine", "type": "client"}).status_code == 403
    assert _assign(client, jane, uid, contoso["id"], "2026-10-01").status_code == 403


def test_another_companys_clients_are_invisible(client: TestClient, admin_headers: dict, acme: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    theirs = _party(client, acme["owner"], "Acme Client")
    assert client.get(PARTIES, headers=admin_headers).json() == []
    assert client.put(f"{PARTIES}/{theirs['id']}", headers=admin_headers,
                      json={"name": "Hijacked", "type": "client"}).status_code == 404
    assert client.post(PARTIES, headers=admin_headers,
                       json={"name": "Mine", "type": "client", "parent_party_id": theirs["id"]}).status_code == 404
    assert _assign(client, admin_headers, uid, theirs["id"], "2026-10-01").status_code == 404
    assert _assign(client, acme["owner"], uid, theirs["id"], "2026-10-01").status_code == 404  # Kalven's employee


def test_changes_are_in_the_activity_log(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory
    from app.models import ActivityEvent
    from sqlalchemy import select
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    contoso = _party(client, admin_headers, "Contoso")
    client.put(f"{PARTIES}/{contoso['id']}", headers=admin_headers, json={"name": "Contoso Health", "type": "client"})
    _assign(client, admin_headers, uid, contoso["id"], "2026-10-01")
    with session_factory()() as db:
        events = set(db.scalars(select(ActivityEvent.event)))
    assert {"party_created", "party_updated", "assignment_created"} <= events
