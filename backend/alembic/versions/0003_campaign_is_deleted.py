"""add campaigns.is_deleted (deferred delete / PENDING DELETE)

Revision ID: 0003_campaign_is_deleted
Revises: 0002_nullable_keitaro_id
Create Date: 2026-11-27 02:00:00.000000

Local-first deferred delete: a *pushed* campaign is not removed from Keitaro the
instant the user clicks "Delete". It is flagged ``is_deleted = true`` locally
(PENDING DELETE) and only purged upstream on the next "Push All". This migration
adds that single boolean column (NOT NULL, server_default ``false`` so existing
rows are valid immediately).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_campaign_is_deleted"
down_revision = "0002_nullable_keitaro_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column(
            "is_deleted",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "is_deleted")