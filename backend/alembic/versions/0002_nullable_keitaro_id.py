"""make keitaro_id nullable for local-first drafts

Revision ID: 0002_nullable_keitaro_id
Revises: 0001_initial
Create Date: 2026-11-27 01:00:00.000000

Local-first (draft-first) architecture: a campaign and its streams are created
locally with ``keitaro_id = NULL`` and only receive a Keitaro id after the first
"Push to KT". The existing unique indexes already permit multiple ``NULL``
values in Postgres, so no index change is required here.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_nullable_keitaro_id"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "campaigns",
        "keitaro_id",
        existing_type=sa.Integer(),
        nullable=True,
    )
    op.alter_column(
        "streams",
        "keitaro_id",
        existing_type=sa.Integer(),
        nullable=True,
    )


def downgrade() -> None:
    # Downgrade can fail if any draft rows (keitaro_id IS NULL) still exist;
    # that is expected — drafts must be pushed or discarded before downgrading.
    op.alter_column(
        "streams",
        "keitaro_id",
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.alter_column(
        "campaigns",
        "keitaro_id",
        existing_type=sa.Integer(),
        nullable=False,
    )