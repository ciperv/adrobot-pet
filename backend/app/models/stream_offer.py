"""``StreamOffer`` ORM model and its status enum."""

from __future__ import annotations

import enum

from sqlalchemy import Boolean, Enum as SAEnum, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class OfferStatus(str, enum.Enum):
    """Lifecycle status of an offer inside a stream."""

    active = "active"
    removed = "removed"


class StreamOffer(Base):
    """An offer attached to a stream with its local/synced share weights."""

    __tablename__ = "stream_offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stream_id: Mapped[int] = mapped_column(
        ForeignKey("streams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    offer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    current_share: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    synced_share: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    status: Mapped[OfferStatus] = mapped_column(
        SAEnum(OfferStatus, name="offer_status"),
        default=OfferStatus.active,
        nullable=False,
    )
    synced_status: Mapped[OfferStatus | None] = mapped_column(
        SAEnum(OfferStatus, name="offer_status"),
        nullable=True,
    )

    stream: Mapped["Stream"] = relationship(  # noqa: F821
        back_populates="offers"
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return (
            f"<StreamOffer id={self.id} offer_id={self.offer_id} "
            f"current_share={self.current_share} status={self.status}>"
        )