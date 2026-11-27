"""initial schema: campaigns, streams, stream_offers

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-27 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- campaigns ------------------------------------------------------
    op.create_table(
        "campaigns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("keitaro_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("alias", sa.String(length=255), nullable=True),
        sa.Column(
            "geo",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("domain_id", sa.Integer(), nullable=True),
        sa.Column("group_id", sa.Integer(), nullable=True),
        sa.Column("traffic_source_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_campaigns_keitaro_id", "campaigns", ["keitaro_id"], unique=True
    )

    # --- streams --------------------------------------------------------
    op.create_table(
        "streams",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), nullable=False),
        sa.Column("keitaro_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("schema", sa.String(length=32), nullable=False),
        sa.Column(
            "is_dirty",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"], ["campaigns.id"], ondelete="CASCADE"
        ),
    )
    op.create_index("ix_streams_campaign_id", "streams", ["campaign_id"])
    op.create_index(
        "ix_streams_keitaro_id", "streams", ["keitaro_id"], unique=True
    )

    # --- stream_offers --------------------------------------------------
    # The native enum type is created explicitly (create_type=False on the
    # columns) so the two status columns can share a single Postgres type.
    offer_status = postgresql.ENUM(
        "active", "removed", name="offer_status", create_type=False
    )
    offer_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "stream_offers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stream_id", sa.Integer(), nullable=False),
        sa.Column("offer_id", sa.Integer(), nullable=False),
        sa.Column("offer_name", sa.String(length=255), nullable=False),
        sa.Column("current_share", sa.Integer(), nullable=False),
        sa.Column("synced_share", sa.Integer(), nullable=False),
        sa.Column(
            "is_pinned",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("status", offer_status, nullable=False),
        sa.Column("synced_status", offer_status, nullable=True),
        sa.ForeignKeyConstraint(
            ["stream_id"], ["streams.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_stream_offers_stream_id", "stream_offers", ["stream_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_stream_offers_stream_id", table_name="stream_offers")
    op.drop_table("stream_offers")
    postgresql.ENUM(
        "active", "removed", name="offer_status", create_type=False
    ).drop(op.get_bind(), checkfirst=True)

    op.drop_index("ix_streams_keitaro_id", table_name="streams")
    op.drop_index("ix_streams_campaign_id", table_name="streams")
    op.drop_table("streams")

    op.drop_index("ix_campaigns_keitaro_id", table_name="campaigns")
    op.drop_table("campaigns")