"""Pure weight-math helpers for the stream editor (Module 2).

This module contains **no** database or ORM imports so it can be unit-tested in
isolation. Every function operates on any object that exposes the attributes
``current_share`` (int), ``is_pinned`` (bool) and ``status`` (str or enum whose
``value`` is ``"active"`` / ``"removed"``) — in production these are
``StreamOffer`` ORM rows, in tests they are lightweight stand-ins.

Weight algorithm (AGENTS.md section 2, Module 2)
------------------------------------------------
* The sum of ``current_share`` over the **active** offers of a stream is always
  exactly ``100`` whenever there is at least one active offer.
* Pinned offers (``is_pinned is True``) keep their weight untouched.
* The remaining percentage ``100 - sum(pinned)`` is split **evenly** among the
  unpinned active offers using integer division; the rounding remainder is added
  to the **last** unpinned active offer so the total is strictly ``100``.

Edge cases
----------
* No active offers  -> every share is left/forced to ``0`` (no division).
* Single active offer (unpinned) -> it receives the whole ``100``.
* All active offers pinned with a sum ``!= 100`` -> :class:`ShareCalculationError`
  (a clear domain error the API layer maps to HTTP 422).
* Pinned weights summing to more than ``100`` -> :class:`ShareCalculationError`.
* Manual share above the available limit (``100 - sum(other pinned)``) ->
  clamped to the limit by default (``clamp=True``); pass ``clamp=False`` to
  reject with :class:`ShareCalculationError` instead.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

TOTAL = 100


class ShareCalculationError(Exception):
    """Raised when the requested weight state is mathematically impossible."""


@runtime_checkable
class ShareOffer(Protocol):
    """Structural type of anything the calculator can operate on."""

    current_share: int
    is_pinned: bool
    status: Any


def _status_value(offer: Any) -> str | None:
    """Return the offer status as a plain string (``"active"``/``"removed"``)."""

    status = getattr(offer, "status", None)
    if status is None:
        return None
    # ``OfferStatus`` is a ``str`` enum, so ``.value`` is the plain string;
    # plain strings (used in tests) are returned unchanged.
    return getattr(status, "value", status)


def is_active(offer: Any) -> bool:
    """Return ``True`` when the offer is currently active."""

    return _status_value(offer) == "active"


def _active(offers: list[Any]) -> list[Any]:
    return [offer for offer in offers if is_active(offer)]


def recalc(offers: list[Any]) -> list[Any]:
    """Redistribute ``current_share`` so active offers sum to exactly ``100``.

    Mutates and returns the same ``offers`` list. Removed offers are forced to
    ``current_share = 0``. Raises :class:`ShareCalculationError` for an
    impossible pinned configuration.
    """

    active = _active(offers)

    # No active offers: nothing to distribute, everything is zero.
    if not active:
        for offer in offers:
            offer.current_share = 0
        return offers

    pinned = [offer for offer in active if offer.is_pinned]
    unpinned = [offer for offer in active if not offer.is_pinned]
    pinned_sum = sum(offer.current_share for offer in pinned)

    # Every active offer is pinned: the pinned weights must already total 100.
    if not unpinned:
        if pinned_sum != TOTAL:
            raise ShareCalculationError(
                "All active offers are pinned but their weights sum to "
                f"{pinned_sum}, not {TOTAL}. Unpin at least one offer or adjust "
                "the pinned weights so they total 100."
            )
        return offers

    remaining = TOTAL - pinned_sum
    if remaining < 0:
        raise ShareCalculationError(
            "Pinned offer weights sum to "
            f"{pinned_sum}, which exceeds {TOTAL}. Reduce the pinned weights."
        )

    # Even split with the rounding remainder carried by the LAST unpinned offer.
    count = len(unpinned)
    base = remaining // count
    remainder = remaining - base * count
    for offer in unpinned:
        offer.current_share = base
    unpinned[-1].current_share += remainder

    return offers


def set_share(
    offer: Any,
    value: int,
    offers: list[Any] | None = None,
    *,
    clamp: bool = True,
) -> int:
    """Set a single offer's ``current_share`` and return the applied value.

    The upper bound is ``100 - sum(other pinned active offers)`` when ``offers``
    is supplied, otherwise ``100``. Values below ``0`` are floored to ``0``.
    When ``value`` exceeds the limit it is clamped (``clamp=True``, the
    documented default) or rejected with :class:`ShareCalculationError`
    (``clamp=False``).
    """

    if value < 0:
        if clamp:
            value = 0
        else:
            raise ShareCalculationError("Share cannot be negative.")

    limit = TOTAL
    if offers is not None:
        other_pinned = sum(
            other.current_share
            for other in offers
            if other is not offer and is_active(other) and other.is_pinned
        )
        limit = max(TOTAL - other_pinned, 0)

    if value > limit:
        if clamp:
            value = limit
        else:
            raise ShareCalculationError(
                f"Share {value} exceeds the available limit of {limit} "
                f"(100 minus other pinned weights)."
            )

    offer.current_share = value
    return value


def toggle_pin(offer: Any) -> bool:
    """Flip ``offer.is_pinned`` and return the new pinned state."""

    offer.is_pinned = not offer.is_pinned
    return offer.is_pinned


def remove_offer(offer: Any, removed_status: Any = "removed") -> Any:
    """Soft-remove an offer: ``removed`` status, zero weight, unpinned.

    ``removed_status`` defaults to the plain string ``"removed"``; the service
    layer passes ``OfferStatus.removed`` so the ORM enum is stored. Pure: it
    does not recalculate — call :func:`recalc` afterwards.
    """

    offer.status = removed_status
    offer.current_share = 0
    offer.is_pinned = False
    return offer


def bring_back(offer: Any, active_status: Any = "active") -> Any:
    """Restore a removed offer to ``active`` (weight is set by :func:`recalc`).

    ``active_status`` defaults to ``"active"``; the service layer passes
    ``OfferStatus.active``. Pure: call :func:`recalc` afterwards to assign a
    weight.
    """

    offer.status = active_status
    return offer