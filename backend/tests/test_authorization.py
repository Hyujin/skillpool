import pytest

from app.core.authorization import Permission, has_permission, privileged_roles_for
from app.core.security import create_access_token
from app.shared.models import Employee


BASELINE = {
    Permission.IDENTITY_READ, Permission.PROFILE_READ, Permission.PROFILE_WRITE,
    Permission.QUALIFICATIONS_MANAGE, Permission.FILES_MANAGE, Permission.EXPERIENCE_SELF,
    Permission.INVITATION_RESPOND, Permission.INVITATION_PARTICIPATE, Permission.EVALUATION_PARTICIPATE,
}
MANAGER = {
    Permission.PROJECT_MANAGE, Permission.CANDIDATE_EVALUATE, Permission.INVITATION_MANAGE,
    Permission.ASSIGNMENT_MANAGE, Permission.WORKFORCE_READ, Permission.PERFORMANCE_TRACK_MANAGE,
    Permission.PERFORMANCE_REVIEW,
}
ADMIN = {
    Permission.ACCOUNT_DIRECTORY, Permission.ACCOUNT_PROVISION, Permission.PERFORMANCE_REVIEW,
    Permission.PERFORMANCE_ADMINISTER,
    Permission.HR_HANDOFF_REVIEW, Permission.HR_HANDOFF_DECIDE,
}


@pytest.mark.parametrize(("role", "extra"), [
    ("employee", set()), ("legacy-unknown", set()),
    ("hr", {Permission.HR_PERSONNEL_READ, Permission.HR_PERSONNEL_WRITE, Permission.HR_ORGANIZATION_WRITE,
            Permission.HR_ONBOARDING_VERIFY, Permission.HR_HANDOFF_MANAGE}),
    ("MANAGER", MANAGER), ("Admin", ADMIN),
])
def test_operation_grants_preserve_role_equivalence(role, extra):
    assert {p for p in Permission if has_permission(role, p, active=True)} == BASELINE | extra
    assert not any(has_permission(role, p, active=False) for p in Permission)


def test_unknown_permissions_deny_and_reviewer_query_grants_match_registry():
    assert not has_permission("admin", "workspace.hr.enter", active=True)
    assert not has_permission("hr", "hr.employee.read", active=True)
    assert set(privileged_roles_for(Permission.PERFORMANCE_REVIEW)) == {"manager", "admin"}


@pytest.mark.parametrize(("role", "manager", "administrator"), [
    ("employee", False, False), ("hr", False, False), ("legacy-role", False, False),
    ("MANAGER", True, False), ("ADMIN", False, True),
])
def test_http_role_boundaries_keep_baseline_and_distinct_privileges(client, db_session, role, manager, administrator):
    actor = Employee(email="permission-probe@example.com", full_name="Permission probe", role=role,
                     hashed_password="fixture-only", is_active=True)
    db_session.add(actor)
    db_session.flush()
    headers = {"Authorization": f"Bearer {create_access_token(actor.id)}"}
    assert client.get("/auth/me", headers=headers).json()["role"] == role
    assert client.get("/employees/me/profile", headers=headers).status_code == 200
    assert client.get("/manager/projects", headers=headers).status_code == (200 if manager else 403)
    assert client.get("/administration/accounts", headers=headers).status_code == (200 if administrator else 403)
    assert client.get("/performance/administration/cycles", headers=headers).status_code == (200 if administrator else 403)
    actor.is_active = False
    db_session.flush()
    response = client.get("/employees/me/profile", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ACCOUNT_INACTIVE"
