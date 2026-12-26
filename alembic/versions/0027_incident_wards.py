"""The ward each incident is in, saved on the incident and kept current.

* ``civix_ward_at(municipality, point)``: the ward of that municipality that covers the
  point (``IN_WARD``); else, when the point is inside the municipality's own boundary
  but in none of its ward outlines, its nearest ward within 300 m (``NEAREST``). Never
  a ward of another municipality. The one rule for reports, incidents and lookups.
* ``incidents.ward_assignment`` says which of the two gave ``incidents.ward_id``. It
  means nothing once ``ward_id`` is empty (a deleted ward empties ``ward_id`` only).
* A trigger sets both whenever an incident is created or its location or municipality
  changes, whichever code does it.
* Existing incidents are filled in here. ``civix_refresh_incident_wards()`` does the
  same again (after new ward outlines are imported); it changes only rows whose ward
  would change, so running it twice changes nothing the second time.

Revision ID: 0027_incident_wards
Revises: 0026_photo_capture
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0027_incident_wards"
down_revision: str | None = "0026_photo_capture"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WARD_AT = """
CREATE OR REPLACE FUNCTION civix_ward_at(
    muni uuid, pt geometry, max_m double precision DEFAULT 300
) RETURNS TABLE (ward_id uuid, how text)
LANGUAGE sql STABLE AS $$
    SELECT found.ward_id, found.how FROM (
        (SELECT w.id AS ward_id, 'IN_WARD'::text AS how, 0 AS rank, 0::float8 AS dist, w.code
           FROM wards w
          WHERE muni IS NOT NULL AND pt IS NOT NULL
            AND w.municipality_id = muni AND ST_Covers(w.geometry, pt))
        UNION ALL
        (SELECT w.id, 'NEAREST', 1,
                ST_Distance(w.geometry::geography, pt::geography), w.code
           FROM wards w
           JOIN municipalities m ON m.id = w.municipality_id
          WHERE muni IS NOT NULL AND pt IS NOT NULL
            AND w.municipality_id = muni
            AND m.boundary IS NOT NULL AND ST_Covers(m.boundary, pt)
            AND ST_DWithin(w.geometry::geography, pt::geography, max_m))
    ) AS found
    ORDER BY found.rank, found.dist, found.code
    LIMIT 1
$$
"""

TRIGGER_FUNCTION = """
CREATE OR REPLACE FUNCTION civix_incident_ward() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    chosen record;
BEGIN
    IF TG_OP = 'UPDATE'
       AND NEW.location IS NOT DISTINCT FROM OLD.location
       AND NEW.municipality_id IS NOT DISTINCT FROM OLD.municipality_id THEN
        RETURN NEW;
    END IF;
    SELECT * INTO chosen FROM civix_ward_at(NEW.municipality_id, NEW.location);
    NEW.ward_id := chosen.ward_id;
    NEW.ward_assignment := chosen.how;
    RETURN NEW;
END
$$
"""

REFRESH = """
CREATE OR REPLACE FUNCTION civix_refresh_incident_wards() RETURNS integer
LANGUAGE sql AS $$
    WITH wanted AS (
        SELECT i.id, chosen.ward_id, chosen.how
          FROM incidents i
          LEFT JOIN LATERAL civix_ward_at(i.municipality_id, i.location) chosen ON true
    ), changed AS (
        UPDATE incidents i
           SET ward_id = wanted.ward_id, ward_assignment = wanted.how
          FROM wanted
         WHERE wanted.id = i.id
           AND (i.ward_id IS DISTINCT FROM wanted.ward_id
                OR i.ward_assignment IS DISTINCT FROM wanted.how)
        RETURNING 1
    )
    SELECT count(*)::integer FROM changed
$$
"""


def upgrade() -> None:
    op.execute("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS ward_assignment VARCHAR(8)")
    op.execute("ALTER TABLE incidents DROP CONSTRAINT IF EXISTS ck_incidents_ward_assignment")
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT ck_incidents_ward_assignment"
        " CHECK (ward_assignment IS NULL OR ward_assignment IN ('IN_WARD', 'NEAREST'))"
    )
    op.execute(WARD_AT)
    op.execute(TRIGGER_FUNCTION)
    op.execute(REFRESH)
    op.execute("DROP TRIGGER IF EXISTS incidents_ward ON incidents")
    op.execute(
        "CREATE TRIGGER incidents_ward BEFORE INSERT OR UPDATE OF location, municipality_id"
        " ON incidents FOR EACH ROW EXECUTE FUNCTION civix_incident_ward()"
    )
    op.execute("SELECT civix_refresh_incident_wards()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS incidents_ward ON incidents")
    op.execute("DROP FUNCTION IF EXISTS civix_refresh_incident_wards()")
    op.execute("DROP FUNCTION IF EXISTS civix_incident_ward()")
    op.execute("DROP FUNCTION IF EXISTS civix_ward_at(uuid, geometry, double precision)")
    op.execute("ALTER TABLE incidents DROP CONSTRAINT IF EXISTS ck_incidents_ward_assignment")
    op.execute("ALTER TABLE incidents DROP COLUMN IF EXISTS ward_assignment")
