"""Unit tests for the pure weight-math module ``share_calculator``.

These tests use a tiny dataclass stand-in for ``StreamOffer`` so they exercise
the calculator without any database or ORM. Run with ``pytest`` from the
``backend/`` directory.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from app.services.share_calculator import (
    ShareCalculationError,
    bring_back,
    recalc,
    remove_offer,
    set_share,
    toggle_pin,
)


@dataclass
class Offer:
    """Minimal stand-in exposing the attributes the calculator reads/writes."""

    current_share: int = 0
    is_pinned: bool = False
    status: str = "active"


def shares(offers: list[Offer]) -> list[int]:
    return [offer.current_share for offer in offers]


# --------------------------------------------------------------------------- #
# Basic distribution
# --------------------------------------------------------------------------- #
def test_basic_split_sums_to_100():
    offers = [Offer(), Offer(), Offer()]
    recalc(offers)
    assert sum(shares(offers)) == 100
    # Even split with the remainder on the last unpinned offer.
    assert shares(offers) == [33, 33, 34]


def test_single_active_offer_gets_100():
    offers = [Offer()]
    recalc(offers)
    assert shares(offers) == [100]


def test_no_active_offers_all_zero():
    offers = [
        Offer(current_share=40, status="removed"),
        Offer(current_share=60, status="removed"),
    ]
    recalc(offers)
    assert shares(offers) == [0, 0]


# --------------------------------------------------------------------------- #
# Pinned offers
# --------------------------------------------------------------------------- #
def test_pinned_offer_keeps_weight():
    pinned = Offer(current_share=40, is_pinned=True)
    a = Offer()
    b = Offer()
    recalc([pinned, a, b])
    assert pinned.current_share == 40
    assert sum(shares([pinned, a, b])) == 100
    assert shares([pinned, a, b]) == [40, 30, 30]


def test_rounding_remainder_lands_on_last_unpinned():
    pinned = Offer(current_share=34, is_pinned=True)
    a = Offer()
    b = Offer()
    c = Offer()
    recalc([pinned, a, b, c])
    # remaining = 66 split over 3 -> 22 each, no remainder here; use 2 instead.
    assert shares([pinned, a, b, c]) == [34, 22, 22, 22]

    pinned2 = Offer(current_share=50, is_pinned=True)
    x = Offer()
    y = Offer()
    z = Offer()
    recalc([pinned2, x, y, z])
    # remaining = 50 over 3 -> 16 each + remainder 2 on the last unpinned.
    assert shares([pinned2, x, y, z]) == [50, 16, 16, 18]
    assert sum(shares([pinned2, x, y, z])) == 100


def test_all_pinned_sum_equals_100_is_allowed():
    offers = [Offer(current_share=40, is_pinned=True),
              Offer(current_share=60, is_pinned=True)]
    recalc(offers)
    assert shares(offers) == [40, 60]


def test_all_pinned_sum_not_100_raises():
    offers = [Offer(current_share=40, is_pinned=True),
              Offer(current_share=40, is_pinned=True)]
    with pytest.raises(ShareCalculationError):
        recalc(offers)


def test_pinned_over_100_raises():
    # Pinned weights already exceed 100 while an unpinned offer still needs a
    # share -> remaining is negative -> impossible.
    offers = [Offer(current_share=80, is_pinned=True),
              Offer(current_share=30, is_pinned=True),
              Offer()]
    with pytest.raises(ShareCalculationError):
        recalc(offers)


# --------------------------------------------------------------------------- #
# Manual share input
# --------------------------------------------------------------------------- #
def test_set_share_within_limit():
    offer = Offer()
    applied = set_share(offer, 30)
    assert applied == 30
    assert offer.current_share == 30


def test_set_share_over_limit_clamps_by_default():
    pinned = Offer(current_share=70, is_pinned=True)
    target = Offer()
    offers = [pinned, target]
    applied = set_share(target, 50, offers)  # limit = 100 - 70 = 30
    assert applied == 30
    assert target.current_share == 30


def test_set_share_over_limit_rejects_when_not_clamping():
    pinned = Offer(current_share=70, is_pinned=True)
    target = Offer()
    with pytest.raises(ShareCalculationError):
        set_share(target, 50, [pinned, target], clamp=False)


def test_set_share_negative_floors_to_zero():
    offer = Offer()
    assert set_share(offer, -5) == 0
    assert offer.current_share == 0


# --------------------------------------------------------------------------- #
# Pin / remove / bring-back
# --------------------------------------------------------------------------- #
def test_toggle_pin_flips_flag():
    offer = Offer()
    assert toggle_pin(offer) is True
    assert offer.is_pinned is True
    assert toggle_pin(offer) is False


def test_remove_then_recalc_redistributes():
    offers = [Offer(current_share=34), Offer(current_share=33), Offer(current_share=34)]
    remove_offer(offers[1], "removed")
    assert offers[1].current_share == 0
    assert offers[1].is_pinned is False
    assert offers[1].status == "removed"
    recalc(offers)
    # Two active offers split 100 evenly.
    assert shares(offers) == [50, 0, 50]
    assert sum(shares(offers)) == 100


def test_bring_back_then_recalc():
    offers = [Offer(current_share=50), Offer(current_share=0, status="removed"),
              Offer(current_share=50)]
    bring_back(offers[1], "active")
    assert offers[1].status == "active"
    recalc(offers)
    assert shares(offers) == [33, 33, 34]
    assert sum(shares(offers)) == 100


def test_remove_all_leaves_zero():
    offers = [Offer(current_share=100)]
    remove_offer(offers[0], "removed")
    recalc(offers)
    assert shares(offers) == [0]