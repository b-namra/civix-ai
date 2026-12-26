"""Store whether a staff account is limited to wards or covers its whole municipality.

Until now "no rows in staff_wards" meant municipality-wide, so an account whose wards
were all deleted (staff_wards rows cascade with their ward) silently gained its whole
municipality. ``users.ward_limited`` now says it outright.

Every account keeps the access it has today: an account with ward rows is ward-limited,
every other account is municipality-wide. Accounts the data can't classify for certain
keep today's access too, and are listed in the migration output and in the audit log
(action ``migration.ward_access.review``) so an administrator can check each one:

* ``WARDS_REMOVED``: staff with no wards now, whose last ward change in the audit log
  gave it wards. Its wards were probably deleted; it stays municipality-wide.
* ``ROLE_IGNORES_WARDS``: a citizen or administrator with ward rows, which its role
  never used. It stays unlimited.
* ``WARDS_IN_OTHER_MUNICIPALITY``: staff with a ward outside its own municipality. It
  stays ward-limited.

Revision ID: 0025_ward_access
Revises: 0024_staff_wards
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa

from alembic import op

revision: str = "0025_ward_access"
down_revision: str | None = "0024_staff_wards"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

_REVIEW = sa.text(
    """
    WITH last_change AS (
        SELECT DISTINCT ON (a.resource_id) a.resource_id, a.new_value
        FROM audit_log a
        WHERE a.resource_type = 'user'
          AND a.action IN ('admin.staff.create', 'admin.staff.edit')
        ORDER BY a.resource_id, a.created_at DESC
    )
    SELECT u.id, 'WARDS_REMOVED' AS reason
    FROM users u JOIN last_change c ON c.resource_id = u.id::text
    WHERE u.role NOT IN ('CITIZEN', 'SYSTEM_ADMIN')
      AND NOT EXISTS (SELECT 1 FROM staff_wards s WHERE s.user_id = u.id)
      AND jsonb_typeof(c.new_value -> 'ward_codes') = 'array'
      AND jsonb_array_length(c.new_value -> 'ward_codes') > 0
    UNION ALL
    SELECT u.id, 'ROLE_IGNORES_WARDS'
    FROM users u
    WHERE u.role IN ('CITIZEN', 'SYSTEM_ADMIN')
      AND EXISTS (SELECT 1 FROM staff_wards s WHERE s.user_id = u.id)
    UNION ALL
    SELECT u.id, 'WARDS_IN_OTHER_MUNICIPALITY'
    FROM users u
    WHERE u.role NOT IN ('CITIZEN', 'SYSTEM_ADMIN')
      AND EXISTS (
        SELECT 1 FROM staff_wards s JOIN wards w ON w.id = s.ward_id
        WHERE s.user_id = u.id AND w.municipality_id IS DISTINCT FROM u.municipality_id
      )
    ORDER BY 2, 1
    """
)


def classify(bind: Any) -> list[tuple[Any, str]]:
    """Mark today's ward-limited accounts, and list and log the ones in doubt."""
    bind.execute(
        sa.text(
            """
            UPDATE users u SET ward_limited = true
            WHERE u.role NOT IN ('CITIZEN', 'SYSTEM_ADMIN')
              AND EXISTS (SELECT 1 FROM staff_wards s WHERE s.user_id = u.id)
            """
        )
    )
    rows = [(row[0], str(row[1])) for row in bind.execute(_REVIEW).all()]
    for user_id, reason in rows:
        logger.warning("Ward access needs review: account %s (%s)", user_id, reason)
        bind.execute(
            sa.text(
                """
                INSERT INTO audit_log (id, action, resource_type, resource_id, new_value)
                VALUES (gen_random_uuid(), 'migration.ward_access.review', 'user', :id,
                        jsonb_build_object('reason', CAST(:reason AS text)))
                """
            ),
            {"id": str(user_id), "reason": reason},
        )
    (logger.warning if rows else logger.info)("Ward access: %d account(s) need review", len(rows))
    return rows


def upgrade() -> None:
    op.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS ward_limited BOOLEAN NOT NULL DEFAULT false"
    )
    classify(op.get_bind())


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS ward_limited")
