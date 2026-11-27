"""``Stream`` ORM model."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Stream(Base):
    """A Keitaro flow (stream) belonging to a campaign."""

    __tablename__ = "streams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Nullable: a locally-created draft stream has no Keitaro stream yet
    # (``None``) until the first "Push to KT" creates it on the server.
    keitaro_id: Mapped[int | None] = mapped_column(
        Integer, unique=True, index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    schema: Mapped[str] = mapped_column(String(32), nullable=False)
    # Redirect target for a ``schema == "redirect"`` stream. Kept on the stream
    # (not just a service constant) so the UI can edit it and Push/Cancel sync it
    # via ``action_payload``. ``None`` for landings streams / never-configured
    # drafts (push falls back to ``REDIRECT_URL``).
    redirect_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    # Comma-separated country codes for the redirect stream's country *accept*
    # filter (e.g. ``"MX,AU,RO"``). ``None`` -> fall back to the campaign geo at
    # push time. ``None`` for landings streams.
    geo_filters: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_dirty: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    campaign: Mapped["Campaign"] = relationship(  # noqa: F821
        back_populates="streams"
    )
    offers: Mapped[list["StreamOffer"]] = relationship(  # noqa: F821
        back_populates="stream",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"<Stream id={self.id} keitaro_id={self.keitaro_id} "
            f"position={self.position} schema={self.schema!r}>"
        )