"""Code-defined operation grants. Domain services still authorize resources and transitions."""

from enum import StrEnum

from fastapi import HTTPException


class Permission(StrEnum):
    IDENTITY_READ = "identity.self.read"
    PROFILE_READ = "profile.self.read"
    PROFILE_WRITE = "profile.self.write"
    QUALIFICATIONS_MANAGE = "profile.qualifications.manage"
    FILES_MANAGE = "profile.files.manage"
    EXPERIENCE_SELF = "staffing.experience.self"
    INVITATION_RESPOND = "staffing.invitation.respond"
    INVITATION_PARTICIPATE = "staffing.invitation.participate"
    PROJECT_MANAGE = "staffing.project.manage"
    CANDIDATE_EVALUATE = "staffing.candidate.evaluate"
    INVITATION_MANAGE = "staffing.invitation.manage"
    ASSIGNMENT_MANAGE = "staffing.assignment.manage"
    WORKFORCE_READ = "staffing.workforce.read"
    ACCOUNT_DIRECTORY = "accounts.directory.read"
    ACCOUNT_PROVISION = "accounts.provision.manage"
    EVALUATION_PARTICIPATE = "performance.evaluation.participate"
    PERFORMANCE_TRACK_MANAGE = "performance.track.manage"
    PERFORMANCE_REVIEW = "performance.review.assigned"
    PERFORMANCE_ADMINISTER = "performance.program.administer"
    HR_PERSONNEL_READ = "hr.personnel.read"
    HR_PERSONNEL_WRITE = "hr.personnel.write"
    HR_ORGANIZATION_WRITE = "hr.organization.write"
    HR_ONBOARDING_VERIFY = "hr.onboarding.verify"
    HR_HANDOFF_MANAGE = "hr.handoff.manage"
    HR_HANDOFF_REVIEW = "hr.handoff.review"
    HR_HANDOFF_DECIDE = "hr.handoff.decide"


# Compatibility with existing active-account endpoints, including unknown
# roles. Changing this baseline requires a separate policy decision.
_ACTIVE_ACCOUNT = frozenset({
    Permission.IDENTITY_READ, Permission.PROFILE_READ, Permission.PROFILE_WRITE,
    Permission.QUALIFICATIONS_MANAGE, Permission.FILES_MANAGE, Permission.EXPERIENCE_SELF,
    Permission.INVITATION_RESPOND, Permission.INVITATION_PARTICIPATE, Permission.EVALUATION_PARTICIPATE,
})
_ROLE_GRANTS = {
    "hr": frozenset({
        Permission.HR_PERSONNEL_READ, Permission.HR_PERSONNEL_WRITE, Permission.HR_ORGANIZATION_WRITE,
        Permission.HR_ONBOARDING_VERIFY, Permission.HR_HANDOFF_MANAGE,
    }),
    "manager": frozenset({
        Permission.PROJECT_MANAGE, Permission.CANDIDATE_EVALUATE, Permission.INVITATION_MANAGE,
        Permission.ASSIGNMENT_MANAGE, Permission.WORKFORCE_READ, Permission.PERFORMANCE_TRACK_MANAGE,
        Permission.PERFORMANCE_REVIEW,
    }),
    "admin": frozenset({
        Permission.ACCOUNT_DIRECTORY, Permission.ACCOUNT_PROVISION, Permission.PERFORMANCE_REVIEW,
        Permission.PERFORMANCE_ADMINISTER,
        Permission.HR_HANDOFF_REVIEW, Permission.HR_HANDOFF_DECIDE,
    }),
}


def privileged_roles_for(permission: Permission) -> tuple[str, ...]:
    """Return explicit role grants for resource queries that also check activity."""
    return tuple(role for role, grants in _ROLE_GRANTS.items() if permission in grants)


def has_permission(role: str, permission: Permission, *, active: bool) -> bool:
    return active and (permission in _ACTIVE_ACCOUNT or permission in _ROLE_GRANTS.get(role.lower(), ()))


def enforce_permission(actor, permission: Permission, *, detail: str) -> None:
    if not has_permission(actor.role, permission, active=actor.is_active):
        raise HTTPException(status_code=403, detail=detail)
