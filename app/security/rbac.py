"""Central Civix role/permission matrix.

Authentication is delegated to an identity provider or trusted reverse proxy;
this module is the authoritative application-side authorization layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from app.domain.enums import UserRole


class Permission(StrEnum):
    VIEW_INTERNAL_OBSERVATIONS = "view_internal_observations"
    VERIFY_INCIDENT = "verify_incident"
    ALTER_CLASSIFICATION = "alter_classification"
    CHANGE_SEVERITY = "change_severity"
    PUBLISH_INCIDENT = "publish_incident"
    SUPPRESS_PUBLIC_VISIBILITY = "suppress_public_visibility"
    APPROVE_ALERT = "approve_alert"
    APPROVE_ROAD_CLOSURE = "approve_road_closure"
    APPROVE_REROUTE = "approve_reroute"
    ASSIGN_INCIDENT = "assign_incident"
    RESOLVE_INCIDENT = "resolve_incident"
    REOPEN_INCIDENT = "reopen_incident"
    VIEW_SENSITIVE_EVIDENCE = "view_sensitive_evidence"
    VIEW_AUDIT_HISTORY = "view_audit_history"
    MANAGE_MUNICIPALITY_CONFIGURATION = "manage_municipality_configuration"
    #: Create, edit, end and extend official road updates (closures and the like).
    MANAGE_ROAD_UPDATES = "manage_road_updates"


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.CITIZEN: frozenset(),
    UserRole.MUNICIPAL_VIEWER: frozenset({Permission.VIEW_INTERNAL_OBSERVATIONS}),
    UserRole.MUNICIPAL_REVIEWER: frozenset(
        {
            Permission.VIEW_INTERNAL_OBSERVATIONS,
            Permission.VERIFY_INCIDENT,
            Permission.ALTER_CLASSIFICATION,
            Permission.CHANGE_SEVERITY,
            Permission.VIEW_SENSITIVE_EVIDENCE,
        }
    ),
    UserRole.MUNICIPAL_OPERATOR: frozenset(
        {
            Permission.VIEW_INTERNAL_OBSERVATIONS,
            Permission.ASSIGN_INCIDENT,
            Permission.RESOLVE_INCIDENT,
            Permission.REOPEN_INCIDENT,
            Permission.MANAGE_ROAD_UPDATES,
        }
    ),
    UserRole.MUNICIPAL_SUPERVISOR: frozenset(Permission),
    UserRole.SYSTEM_ADMIN: frozenset(Permission),
}


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    role: UserRole
    municipality_id: UUID | None
    external_subject: str | None = None
    #: When the account was created; used to give brand-new accounts less weight.
    account_created_at: datetime | None = None
    #: Wards a staff account is limited to (when ``ward_limited``).
    ward_ids: frozenset[UUID] = frozenset()
    #: The account is limited to ``ward_ids``. False means its whole municipality.
    ward_limited: bool = False

    @property
    def wards_missing(self) -> bool:
        """Limited to wards, but none are left: it may not act until an admin sets them."""
        return self.ward_limited and not self.ward_ids

    def can(self, permission: Permission) -> bool:
        if self.wards_missing:
            return False
        return permission in ROLE_PERMISSIONS[self.role]


#: The answer to a ward-limited account with no wards left, wherever it tries to act.
NO_WARDS_DETAIL = {
    "code": "NO_WARDS",
    "message": "Your account is limited to wards and has none now. "
    "Ask an administrator to set your wards.",
}


def staff_only(guard: Any) -> Any:
    """Mark a route guard that no citizen can pass, so the boundary test probes the
    routes it protects with a citizen token."""
    guard.staff_only = True
    return guard


def has_permission(role: UserRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]


def assert_same_municipality(principal: Principal, resource_municipality_id: UUID) -> None:
    if principal.role is UserRole.SYSTEM_ADMIN:
        return
    if principal.municipality_id != resource_municipality_id:
        raise PermissionError("Cross-municipality access is forbidden")


__all__ = [
    "Permission",
    "NO_WARDS_DETAIL",
    "Principal",
    "ROLE_PERMISSIONS",
    "assert_same_municipality",
    "has_permission",
    "staff_only",
]
