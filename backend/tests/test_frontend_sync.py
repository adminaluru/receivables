"""Backend ↔ frontend contract: every call in frontend/src/api/client.ts must hit a real route with
the right method, and the account/audit types in frontend/src/api/types.ts must have exactly the
fields the API returns. Catches a renamed route or field before a user does."""
import re
from pathlib import Path

import pytest

from app import schemas
from app.main import app

FRONTEND_API = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api"
pytestmark = pytest.mark.skipif(not FRONTEND_API.exists(), reason="frontend not checked out")


def _client_calls() -> list[tuple[str, str]]:
    """(METHOD, path) for every request<...>('/api/...') in client.ts, path params as {p}."""
    text = (FRONTEND_API / "client.ts").read_text(encoding="utf-8")
    calls = []
    for m in re.finditer(r"request<[^(]*\(\s*(['`])(/api/[^'`]*)\1", text):
        nxt = text.find("request<", m.end())
        tail = text[m.end(): nxt if nxt != -1 else len(text)]
        method = re.search(r"method:\s*'(\w+)'", tail)
        path = m.group(2).split("?")[0]
        path = re.sub(r"/\$\{[^}]+\}", "/{p}", path)  # /${id} → /{p}
        path = re.sub(r"\$\{[^}]+\}$", "", path)      # trailing ${weekParam(day)} builds a query string
        calls.append(((method.group(1) if method else "GET").upper(), path))
    return calls


def _routes() -> set[tuple[str, str]]:
    out = set()
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            out.add((method.upper(), re.sub(r"\{[^}]+\}", "{p}", path)))
    return out


def test_every_frontend_call_has_a_backend_route() -> None:
    calls = _client_calls()
    assert len(calls) > 40  # the parser found the client's calls
    missing = [c for c in calls if c not in _routes()]
    assert not missing, f"frontend calls with no backend route: {missing}"


def test_account_management_routes_are_all_used_by_the_frontend() -> None:
    account_routes = {r for r in _routes() if re.match(r"/api/admin/(users|admins|audit)", r[1])
                      and not re.search(r"/(reports|overview|receipts|timesheets|rates)", r[1])}
    unused = account_routes - set(_client_calls())
    assert not unused, f"account routes the UI never calls: {unused}"


def _ts_fields(interface: str) -> set[str]:
    text = (FRONTEND_API / "types.ts").read_text(encoding="utf-8")
    m = re.search(rf"export interface {interface}\b[^{{]*\{{(.*?)\n\}}", text, re.S)
    assert m, f"interface {interface} not found in types.ts"
    return set(re.findall(r"^\s+(\w+)\??:", m.group(1), re.M))


@pytest.mark.parametrize("model, interface", [
    (schemas.UserOut, "UserOut"),
    (schemas.AccountListItem, "AccountListItem"),
    (schemas.PendingCounts, "PendingCounts"),
    (schemas.LeadIn, "LeadIn"),
    (schemas.TokenResponse, "TokenResponse"),
    (schemas.AccountWithPassword, "AccountWithPassword"),
    (schemas.AuditEntryOut, "AuditEntry"),
    (schemas.NewAdminAlert, "NewAdminAlert"),
    (schemas.InquiryIn, "InquiryIn"),
    (schemas.InquiryOut, "InquiryOut"),
    (schemas.ProfilePersonalIn, "ProfilePersonalIn"),
    (schemas.ProfileAssignmentIn, "ProfileAssignmentIn"),
    (schemas.NotificationSettingOut, "NotificationSettingOut"),
    (schemas.NotificationSettings, "NotificationSettings"),
    (schemas.AdvanceOut, "AdvanceOut"),
    (schemas.AdvanceSummary, "AdvanceSummary"),
    (schemas.RepaymentOut, "RepaymentOut"),
    (schemas.BillRateIn, "BillRateIn"),
    (schemas.ContactIn, "ContactIn"),
    (schemas.RecipientLine, "RecipientLine"),
    (schemas.ClientEmailEdit, "ClientEmailEdit"),
    (schemas.ProfileClientContact, "ProfileClientContact"),
    (schemas.ProfileClientAssignment, "ProfileClientAssignment"),
    (schemas.ProfileClientsPreview, "ProfileClientsPreview"),
    (schemas.ProfileClientsResult, "ProfileClientsResult"),
    (schemas.ProfileClientParty, "ProfileClientParty"),
    (schemas.ImportIssue, "ImportIssue"),
    (schemas.ImportCounts, "ImportCounts"),
    (schemas.ImportCreated, "ImportCreated"),
    (schemas.ImportPreview, "ImportPreview"),
    (schemas.ImportResult, "ImportResult"),
    (schemas.ReminderTimesIn, "ReminderTimesIn"),
    (schemas.ReminderTimesOut, "ReminderTimesOut"),
    (schemas.PoAmendIn, "PoAmendIn"),
    (schemas.PoVersionOut, "PoVersionOut"),
    (schemas.PoFlagOut, "PoFlagOut"),
    (schemas.ClientApprovalRequestIn, "ClientApprovalRequestIn"),
    (schemas.ClientApprovalReceivedIn, "ClientApprovalReceivedIn"),
    (schemas.ClientApprovalOut, "ClientApprovalOut"),
    (schemas.ApprovalToRequestOut, "ApprovalToRequestOut"),
    (schemas.ApprovalEvidenceOut, "ApprovalEvidenceOut"),
    (schemas.PublicApprovalOut, "PublicApprovalOut"),
    (schemas.AgentProposalOut, "AgentProposalOut"),
    (schemas.ProposalFactOut, "ProposalFactOut"),
    (schemas.ProposalRecipientOut, "ProposalRecipientOut"),
    (schemas.AgentNoteOut, "AgentNoteOut"),
])
def test_types_match_schemas(model, interface: str) -> None:
    assert _ts_fields(interface) == set(model.model_fields), interface


def test_role_values_match() -> None:
    from app.models import Role

    text = (FRONTEND_API / "types.ts").read_text(encoding="utf-8")
    ts_roles = set(re.findall(r"'(\w+)'", re.search(r"export type Role = ([^\n]+)", text).group(1)))
    assert ts_roles == {Role.USER, Role.ADMIN, Role.OWNER}
