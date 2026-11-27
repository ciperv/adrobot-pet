"""Integration tests for the local-first (draft-first) architecture.

These drive the FastAPI app end-to-end through ``TestClient`` against a temp
SQLite database and a fake (no-network) Keitaro client. They lock in:

* ``POST /campaigns`` creates **only** a local draft (no Keitaro writes).
* The first ``Push to KT`` materialises the campaign + both streams on the
  server and writes the ids back.
* Cancel of a never-pushed draft deletes it; cancel of a pushed stream reads
  the live server state.
* The MissingGreenlet regression: a freshly created campaign serialises to
  ``CampaignOut`` (with nested ``streams[].offers``) without a 500.
"""

from __future__ import annotations

from typing import Any


def _create_draft(
    client, *, name: str = "My Campaign", geo: str = "MX,AU", offer_id: int = 18001
) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/campaigns",
        json={"name": name, "geo": geo, "offer_id": offer_id},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _stream_by_position(campaign: dict[str, Any], position: int) -> dict[str, Any]:
    return next(s for s in campaign["streams"] if s["position"] == position)


# --------------------------------------------------------------------------- #
# Local-first create
# --------------------------------------------------------------------------- #
def test_create_is_local_only_and_does_not_touch_keitaro(client):
    fake = client.fake
    data = _create_draft(client)

    # Draft has no Keitaro ids yet and is dirty.
    assert data["keitaro_id"] is None
    assert len(data["streams"]) == 2
    assert {s["position"] for s in data["streams"]} == {1, 2}
    for stream in data["streams"]:
        assert stream["keitaro_id"] is None
        assert stream["is_dirty"] is True

    # Stream 2 carries the chosen offer at 100/0 (active, never synced).
    stream2 = _stream_by_position(data, 2)
    assert len(stream2["offers"]) == 1
    offer = stream2["offers"][0]
    assert offer["offer_id"] == 18001
    assert offer["current_share"] == 100
    assert offer["synced_share"] == 0
    assert offer["status"] == "active"
    assert offer["synced_status"] is None

    # No Keitaro create calls whatsoever.
    assert fake.created_campaigns == []
    assert fake.created_streams == []
    assert fake.updated_streams == []


def test_create_rejects_empty_geo(client):
    resp = client.post(
        "/api/v1/campaigns", json={"name": "X", "geo": "  ,  ", "offer_id": 18001}
    )
    assert resp.status_code == 422


# --------------------------------------------------------------------------- #
# MissingGreenlet regression
# --------------------------------------------------------------------------- #
def test_create_response_serialises_nested_offers(client):
    # If create returned an un-reloaded ORM object, Pydantic would lazy-load
    # streams/offers outside the greenlet and 500. A 201 with populated
    # ``streams[].offers`` proves the reload fix works.
    data = _create_draft(client)
    stream2 = _stream_by_position(data, 2)
    assert stream2["offers"], "nested offers must be present in the response"

    # Listing also serialises the full tree.
    listing = client.get("/api/v1/campaigns")
    assert listing.status_code == 200
    rows = listing.json()
    assert len(rows) == 1
    assert rows[0]["streams"][0]["offers"] is not None


# --------------------------------------------------------------------------- #
# Deferred push (the only write path)
# --------------------------------------------------------------------------- #
def test_push_materialises_campaign_and_streams(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Per-stream push on a DRAFT: campaign + ONLY the target stream are created.
    assert len(fake.created_campaigns) == 1
    assert len(fake.created_streams) == 1
    created_campaign = fake.created_campaigns[0]
    assert created_campaign["type"] == "position"
    assert created_campaign["cost_type"] == "CPC"
    assert created_campaign["domain_id"] == 1813
    assert created_campaign["group_id"] == "10332"
    assert created_campaign["traffic_source_id"] == 836

    # The target stream is materialised + clean; the sibling stays a local draft.
    assert body["keitaro_id"] is not None
    pushed_stream2 = _stream_by_position(body, 2)
    assert pushed_stream2["keitaro_id"] is not None
    assert pushed_stream2["is_dirty"] is False
    sibling1 = _stream_by_position(body, 1)
    assert sibling1["keitaro_id"] is None
    assert sibling1["is_dirty"] is True

    # The target stream's offer is now synced at its current share.
    offer = pushed_stream2["offers"][0]
    assert offer["current_share"] == 100
    assert offer["synced_share"] == 100
    assert offer["synced_status"] == "active"

    # The freshly created draft stream was written by the POST; no redundant PUT
    # is issued for it (avoids an orphan/duplicate on a retry).
    assert len(fake.updated_streams) == 0

    # The campaign id is stable across the push.
    assert body["id"] == campaign_id


def test_push_of_already_pushed_stream_only_updates(client):
    fake = client.fake
    data = _create_draft(client)
    stream2 = _stream_by_position(data, 2)
    client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert len(fake.created_campaigns) == 1
    assert len(fake.created_streams) == 1  # only the target stream

    # Second push of the same (now materialised) campaign: no new creates, and
    # exactly one PUT (the first draft push did a POST, not a PUT).
    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 200
    assert len(fake.created_campaigns) == 1
    assert len(fake.created_streams) == 1
    assert len(fake.updated_streams) == 1  # only the second push issues a PUT


# --------------------------------------------------------------------------- #
# Cancel — never-pushed drafts are deleted
# --------------------------------------------------------------------------- #
def test_cancel_never_pushed_stream_deletes_it(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream1 = _stream_by_position(data, 1)

    resp = client.post(f"/api/v1/streams/{stream1['id']}/cancel")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Stream 1 is gone; only stream 2 remains.
    assert {s["position"] for s in body["streams"]} == {2}
    assert fake.created_streams == []  # no Keitaro interaction

    # Persisted deletion.
    listing = client.get("/api/v1/campaigns").json()
    persisted = next(c for c in listing if c["id"] == campaign_id)
    assert {s["position"] for s in persisted["streams"]} == {2}


def test_cancel_never_pushed_campaign_deletes_it(client):
    data = _create_draft(client)
    campaign_id = data["id"]

    resp = client.post(f"/api/v1/campaigns/{campaign_id}/cancel")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["deleted"] is True

    # The campaign is gone from the listing.
    assert client.get("/api/v1/campaigns").json() == []


# --------------------------------------------------------------------------- #
# Cancel — pushed stream is overwritten from the live server
# --------------------------------------------------------------------------- #
def test_cancel_pushed_stream_overwrites_from_live_keitaro(client):
    fake = client.fake
    data = _create_draft(client)
    stream2 = _stream_by_position(data, 2)

    # Push so the stream exists on the fake server.
    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    pushed_stream2 = _stream_by_position(pushed, 2)
    kt_stream_id = pushed_stream2["keitaro_id"]
    offer_id = pushed_stream2["offers"][0]["id"]

    # Pin the local offer so we can prove Cancel drops pins.
    patch = client.patch(
        f"/api/v1/campaigns/{data['id']}/streams/{stream2['id']}"
        f"/offers/{pushed_stream2['offers'][0]['offer_id']}",
        json={"is_pinned": True},
    )
    assert patch.status_code == 200
    assert _stream_by_position(patch.json(), 2)["offers"][0]["is_pinned"] is True

    # Live server now: offer 18001 removed, a brand-new 18002 at share 100.
    fake.streams_by_id[kt_stream_id]["offers"] = [
        {"offer_id": 18002, "share": 100, "state": "active"}
    ]

    resp = client.post(f"/api/v1/streams/{stream2['id']}/cancel")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    cancelled = _stream_by_position(body, 2)
    assert cancelled["is_dirty"] is False

    offers = {o["offer_id"]: o for o in cancelled["offers"]}
    # Removed upstream -> marked removed, zeroed, unpinned.
    assert offers[18001]["status"] == "removed"
    assert offers[18001]["synced_status"] == "removed"
    assert offers[18001]["current_share"] == 0
    assert offers[18001]["is_pinned"] is False
    # New upstream offer -> active at the live share, unpinned.
    assert offers[18002]["status"] == "active"
    assert offers[18002]["current_share"] == 100
    assert offers[18002]["synced_share"] == 100
    assert offers[18002]["is_pinned"] is False
    # The pinned flag did not survive the cancel.
    assert all(o["is_pinned"] is False for o in cancelled["offers"])


def test_cancel_pushed_campaign_overwrites_all_streams(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    kt_campaign_id = pushed["keitaro_id"]
    pushed_stream2 = _stream_by_position(pushed, 2)
    kt_stream_id = pushed_stream2["keitaro_id"]

    # Live server: stream 2 now has a different offer mix.
    fake.live_campaign_streams[kt_campaign_id] = [
        {"id": kt_stream_id, "offers": [{"offer_id": 18002, "share": 100}]}
    ]

    resp = client.post(f"/api/v1/campaigns/{campaign_id}/cancel")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == campaign_id
    cancelled = _stream_by_position(body, 2)
    offers = {o["offer_id"]: o for o in cancelled["offers"]}
    assert offers[18001]["status"] == "removed"
    assert offers[18002]["status"] == "active"
    assert cancelled["is_dirty"] is False


# --------------------------------------------------------------------------- #
# D1: fetch-streams on a never-pushed draft -> 409, no Keitaro call
# --------------------------------------------------------------------------- #
def test_fetch_streams_on_draft_returns_409_without_keitaro_call(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]

    resp = client.post(f"/api/v1/campaigns/{campaign_id}/fetch-streams")
    assert resp.status_code == 409, resp.text
    # No GET /campaigns/None/streams was issued.
    assert fake.get_campaign_streams_calls == 0
    # The draft is untouched.
    persisted = next(
        c for c in client.get("/api/v1/campaigns").json() if c["id"] == campaign_id
    )
    assert persisted["keitaro_id"] is None


# --------------------------------------------------------------------------- #
# D3: push rollback invariant (no partial commit, is_dirty stays True)
# --------------------------------------------------------------------------- #
def test_push_rolls_back_when_create_stream_fails(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    # First push: campaign create may succeed, but stream creation fails.
    fake.raise_on_create_stream = True
    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 502, resp.text

    # No partial local commit: ids remain NULL and the stream stays dirty.
    persisted = next(
        c for c in client.get("/api/v1/campaigns").json() if c["id"] == campaign_id
    )
    assert persisted["keitaro_id"] is None
    for stream in persisted["streams"]:
        assert stream["keitaro_id"] is None
        assert stream["is_dirty"] is True


def test_push_rolls_back_when_update_stream_fails(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    # Materialise the campaign/streams with a clean first push.
    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    pushed_stream2 = _stream_by_position(pushed, 2)
    kt_stream_id = pushed_stream2["keitaro_id"]
    assert kt_stream_id is not None

    # Make a local change (add a second offer) so the stream is dirty again.
    added = client.post(
        f"/api/v1/campaigns/{campaign_id}/streams/{stream2['id']}/offers",
        json={"offer_id": 18002},
    )
    assert added.status_code == 200, added.text
    assert _stream_by_position(added.json(), 2)["is_dirty"] is True

    # The follow-up push fails at the PUT step.
    fake.raise_on_update_stream = True
    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 502, resp.text

    # Dirty state preserved; ids unchanged (no new creates, no commit of clean).
    persisted = next(
        c for c in client.get("/api/v1/campaigns").json() if c["id"] == campaign_id
    )
    persisted_stream2 = _stream_by_position(persisted, 2)
    assert persisted_stream2["is_dirty"] is True
    assert persisted_stream2["keitaro_id"] == kt_stream_id
    assert len(fake.created_campaigns) == 1  # no duplicate campaign create
    # The newly added offer was never synced (no partial commit of synced_*).
    added_offer = next(
        o for o in persisted_stream2["offers"] if o["offer_id"] == 18002
    )
    assert added_offer["synced_status"] is None
    assert added_offer["synced_share"] == 0


# --------------------------------------------------------------------------- #
# D4: cancel error path -> 502 and NO local change
# --------------------------------------------------------------------------- #
def test_cancel_pushed_stream_error_leaves_local_unchanged(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    before = _stream_by_position(pushed, 2)
    before_offer = before["offers"][0]

    # Cancel fails while reading the live stream.
    fake.raise_on_get_stream = True
    resp = client.post(f"/api/v1/streams/{stream2['id']}/cancel")
    assert resp.status_code == 502, resp.text

    # Local state is exactly as before the failed cancel.
    persisted = next(
        c for c in client.get("/api/v1/campaigns").json() if c["id"] == campaign_id
    )
    after = _stream_by_position(persisted, 2)
    after_offer = after["offers"][0]
    assert after["is_dirty"] == before["is_dirty"]
    assert after_offer["current_share"] == before_offer["current_share"]
    assert after_offer["status"] == before_offer["status"]
    assert after_offer["synced_share"] == before_offer["synced_share"]


def test_cancel_pushed_campaign_error_leaves_local_unchanged(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    before_offer = _stream_by_position(pushed, 2)["offers"][0]

    # Campaign cancel fails while reading live streams.
    fake.raise_on_get_campaign_streams = True
    resp = client.post(f"/api/v1/campaigns/{campaign_id}/cancel")
    assert resp.status_code == 502, resp.text

    # The campaign and its offers are untouched.
    persisted = next(
        c for c in client.get("/api/v1/campaigns").json() if c["id"] == campaign_id
    )
    after_offer = _stream_by_position(persisted, 2)["offers"][0]
    assert after_offer["current_share"] == before_offer["current_share"]
    assert after_offer["status"] == before_offer["status"]