"""Road evidence: independence checks on reports, and the risk table's ``assessed`` flag.

Revision ID: 0009_evidence_abuse_and_risk
Revises: 0008_road_evidence
Create Date: 2026-12-19

* ``road_evidence_items`` gains ``source_hash`` and ``device_hash`` (keyed hashes
  of the network address and device id, never the raw values) and
  ``reporter_since`` (when the reporter's account was made), so the rules can
  count one address once and give new accounts less weight.
* ``road_stretch_risk``: the old ``assessed`` time column is renamed
  ``assessed_at``, and a new ``assessed`` boolean says whether the model
  assessed the stretch at all. Existing rows are kept as ``assessed = true``.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0009_evidence_abuse_and_risk"
down_revision: str | None = "0008_road_evidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE road_evidence_items "
        "ADD COLUMN source_hash VARCHAR(64), "
        "ADD COLUMN device_hash VARCHAR(64), "
        "ADD COLUMN reporter_since TIMESTAMP WITH TIME ZONE"
    )
    op.execute(
        "CREATE INDEX ix_road_evidence_items_source "
        "ON road_evidence_items (road_stretch_id, source_hash, observed_at)"
    )
    op.execute("ALTER TABLE road_stretch_risk RENAME COLUMN assessed TO assessed_at")
    op.execute("ALTER TABLE road_stretch_risk ADD COLUMN assessed BOOLEAN NOT NULL DEFAULT true")


def downgrade() -> None:
    op.execute("ALTER TABLE road_stretch_risk DROP COLUMN assessed")
    op.execute("ALTER TABLE road_stretch_risk RENAME COLUMN assessed_at TO assessed")
    op.execute("DROP INDEX IF EXISTS ix_road_evidence_items_source")
    op.execute(
        "ALTER TABLE road_evidence_items "
        "DROP COLUMN reporter_since, DROP COLUMN device_hash, DROP COLUMN source_hash"
    )
