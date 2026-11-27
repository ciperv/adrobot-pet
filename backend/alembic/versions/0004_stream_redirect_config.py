"""add streams.redirect_url + streams.geo_filters (redirect stream config)

Revision ID: 0004_stream_redirect_config
Revises: 0003_campaign_is_deleted
Create Date: 2026-11-28 02:00:00.000000

Persists the redirect configuration on the stream itself (instead of a service
constant): ``redirect_url`` is the target sent to Keitaro as ``action_payload``
and ``geo_filters`` is the comma-separated country list for the redirect
stream's country *accept* filter. Both are nullable — landings streams and
never-configured drafts leave them ``NULL`` (push falls back to the campaign geo
and the default redirect URL).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_stream_redirect_config"
down_revision = "0003_campaign_is_deleted"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "streams",
        sa.Column("redirect_url", sa.String(length=2048), nullable=True),
    )
    op.add_column(
        "streams",
        sa.Column("geo_filters", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("streams", "geo_filters")
    op.drop_column("streams", "redirect_url")