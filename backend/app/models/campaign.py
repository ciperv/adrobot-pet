"""``Campaign`` ORM model."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Campaign(Base):
    """A Keitaro campaign mirrored locally for editing."""

    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Nullable: a locally-created draft has no Keitaro campaign yet (``None``)
    # until the first "Push to KT" materialises it on the server. The unique
    # index still holds because Postgres allows multiple ``NULL`` values.
    keitaro_id: Mapped[int | None] = mapped_column(
        Integer, unique=True, index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    alias: Mapped[str | None] = mapped_column(String(255), nullable=True)
    geo: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    domain_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    group_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    traffic_source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Deferred-delete flag: a pushed campaign is not removed from Keitaro the
    # moment the user clicks "Delete". Instead it is marked ``is_deleted=True``
    # (PENDING DELETE) locally and only purged on the next "Push All" (which
    # issues the upstream ``DELETE`` and drops the local row). Cancel/Discard
    # restores it (``is_deleted=False``). Never-pushed drafts are deleted
    # immediately and never carry this flag.
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    streams: Mapped[list["Stream"]] = relationship(  # noqa: F821
        back_populates="campaign",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Campaign id={self.id} keitaro_id={self.keitaro_id} name={self.name!r}>"