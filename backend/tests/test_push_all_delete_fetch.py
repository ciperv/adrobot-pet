"""Integration tests for the four Local-First features added on top of the
draft-first editor:

* Per-stream ``Push to KT`` — only the target stream is written; on a draft the
  campaign + only that stream are created (siblings stay local drafts).
* ``Push All`` (``POST /campaigns/{id}/push``) — create a whole draft, push only
  dirty streams of an existing campaign, or purge a pending-delete campaign.
* Deferred ``Delete`` (``DELETE /campaigns/{id}``) — drafts vanish at once,
  pushed campaigns are flagged ``is_deleted`` (no Keitaro call) and Cancel
  restores them.
* ``Fetch All`` (``POST /campaigns/fetch-all``) — import missing campaigns,
  refresh clean ones, skip dirty / pending-delete ones, never raise on a 404.

All tests drive the FastAPI app through ``TestClient`` against a temp SQLite DB
and the no-network fake Keitaro client.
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


def _persisted(client, campaign_id: int) -> dict[str, Any]:
    rows = client.get("/api/v1/campaigns").json()
    return next(c for c in rows if c["id"] == campaign_id)


# --------------------------------------------------------------------------- #
# 2. Per-stream push
# --------------------------------------------------------------------------- #
def test_per_stream_push_on_draft_creates_campaign_and_only_target(client):
    fake = client.fake
    data = _create_draft(client)
    stream2 = _stream_by_position(data, 2)

    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Campaign + ONLY the target stream created; the sibling stays a draft.
    assert len(fake.created_campaigns) == 1
    assert len(fake.created_streams) == 1
    sibling1 = _stream_by_position(body, 1)
    target2 = _stream_by_position(body, 2)
    assert sibling1["keitaro_id"] is None
    assert sibling1["is_dirty"] is True
    assert target2["keitaro_id"] is not None
    assert target2["is_dirty"] is False


def test_per_stream_push_on_existing_only_puts_target_leaves_dirty_sibling(client):
    fake = client.fake
    data = _create_draft(client)
    stream2 = _stream_by_position(data, 2)

    # Materialise campaign + stream 2 (stream 1 stays a dirty local draft).
    client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert len(fake.created_streams) == 1

    # Make stream 2 dirty again and push it.
    added = client.post(
        f"/api/v1/campaigns/{data['id']}/streams/{stream2['id']}/offers",
        json={"offer_id": 18002},
    )
    assert added.status_code == 200, added.text

    updates_before = len(fake.updated_streams)
    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Exactly one PUT (the target); no sibling stream was created.
    assert len(fake.updated_streams) == updates_before + 1
    assert len(fake.created_streams) == 1

    sibling1 = _stream_by_position(body, 1)
    target2 = _stream_by_position(body, 2)
    # Dirty sibling is untouched: still a draft and still dirty.
    assert sibling1["keitaro_id"] is None
    assert sibling1["is_dirty"] is True
    # Target is clean.
    assert target2["is_dirty"] is False


# --------------------------------------------------------------------------- #
# 3. Push All
# --------------------------------------------------------------------------- #
def test_push_all_on_draft_creates_campaign_and_all_streams(client):
    fake = client.fake
    data = _create_draft(client)

    resp = client.post(f"/api/v1/campaigns/{data['id']}/push")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert len(fake.created_campaigns) == 1
    assert len(fake.created_streams) == 2
    assert body["keitaro_id"] is not None
    for stream in body["streams"]:
        assert stream["keitaro_id"] is not None
        assert stream["is_dirty"] is False


def test_push_all_on_existing_pushes_only_dirty_streams(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream1 = _stream_by_position(data, 1)

    # First Push All: draft -> both streams created clean (POSTs, no PUTs).
    client.post(f"/api/v1/campaigns/{campaign_id}/push")
    assert len(fake.created_streams) == 2
    assert fake.updated_streams == []

    # Make only stream 1 dirty.
    added = client.post(
        f"/api/v1/campaigns/{campaign_id}/streams/{stream1['id']}/offers",
        json={"offer_id": 18002},
    )
    assert added.status_code == 200, added.text
    assert _stream_by_position(added.json(), 1)["is_dirty"] is True

    resp = client.post(f"/api/v1/campaigns/{campaign_id}/push")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Only the dirty stream got a PUT; the clean sibling was left untouched.
    assert len(fake.updated_streams) == 1
    pushed_stream1 = _stream_by_position(body, 1)
    assert fake.updated_streams[0][0] == pushed_stream1["keitaro_id"]
    assert pushed_stream1["is_dirty"] is False
    assert _stream_by_position(body, 2)["is_dirty"] is False


def test_push_all_purges_pending_delete_campaign(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    # Push so the campaign exists in Keitaro, then flag it pending-delete.
    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    kt_campaign_id = pushed["keitaro_id"]
    deleted = client.delete(f"/api/v1/campaigns/{campaign_id}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["is_deleted"] is True
    assert fake.deleted_campaigns == []  # no Keitaro call yet

    # Push All purges it: DELETE upstream + local removal.
    resp = client.post(f"/api/v1/campaigns/{campaign_id}/push")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["deleted"] is True
    assert f"#{kt_campaign_id}" in body["detail"]
    assert fake.deleted_campaigns == [kt_campaign_id]
    assert client.get("/api/v1/campaigns").json() == []


def test_push_all_purge_ignores_404_from_keitaro(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    kt_campaign_id = pushed["keitaro_id"]
    client.delete(f"/api/v1/campaigns/{campaign_id}")

    # Upstream already gone: the 404 must not block the local purge.
    fake.raise_notfound_on_delete_campaign = True
    resp = client.post(f"/api/v1/campaigns/{campaign_id}/push")
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted"] is True
    assert client.get("/api/v1/campaigns").json() == []


# --------------------------------------------------------------------------- #
# 4. Deferred delete + cancel restores
# --------------------------------------------------------------------------- #
def test_delete_draft_removes_immediately_without_keitaro(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]

    resp = client.delete(f"/api/v1/campaigns/{campaign_id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["deleted"] is True
    assert "Draft" in body["detail"]
    assert fake.deleted_campaigns == []
    assert client.get("/api/v1/campaigns").json() == []


def test_delete_pushed_campaign_flags_pending_without_keitaro(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)
    client.post(f"/api/v1/streams/{stream2['id']}/push")

    resp = client.delete(f"/api/v1/campaigns/{campaign_id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_deleted"] is True
    # The campaign reads as having unsaved changes (streams marked dirty).
    assert all(s["is_dirty"] for s in body["streams"])
    # No Keitaro delete happened — it is deferred to Push All.
    assert fake.deleted_campaigns == []
    # Still present locally.
    assert _persisted(client, campaign_id)["is_deleted"] is True


def test_cancel_restores_pending_delete_campaign(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    kt_campaign_id = pushed["keitaro_id"]
    kt_stream_id = _stream_by_position(pushed, 2)["keitaro_id"]

    # Flag pending-delete, then Cancel/Discard should undo it from live state.
    client.delete(f"/api/v1/campaigns/{campaign_id}")
    fake.live_campaign_streams[kt_campaign_id] = [
        {"id": kt_stream_id, "offers": [{"offer_id": 18001, "share": 100}]}
    ]

    resp = client.post(f"/api/v1/campaigns/{campaign_id}/cancel")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_deleted"] is False
    restored = _stream_by_position(body, 2)
    assert restored["is_dirty"] is False
    assert restored["offers"][0]["offer_id"] == 18001
    # The campaign still exists in Keitaro (Push All was never called).
    assert fake.deleted_campaigns == []


# --------------------------------------------------------------------------- #
# 5. Fetch All from Keitaro
# --------------------------------------------------------------------------- #
def test_fetch_all_creates_missing_campaign(client):
    fake = client.fake
    fake.live_campaigns = [{"id": 7001, "name": "KT Camp", "alias": "kt-camp"}]
    fake.live_campaign_streams[7001] = [
        {"id": 9101, "name": "S1", "position": 1, "schema": "redirect", "offers": []},
        {
            "id": 9102,
            "name": "S2",
            "position": 2,
            "schema": "landings",
            "offers": [{"offer_id": 18001, "share": 100}],
        },
    ]

    resp = client.post("/api/v1/campaigns/fetch-all")
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary == {
        "campaigns_fetched": 1,
        "streams_fetched": 2,
        "campaigns_skipped": 0,
    }

    rows = client.get("/api/v1/campaigns").json()
    assert len(rows) == 1
    camp = rows[0]
    assert camp["keitaro_id"] == 7001
    assert camp["is_deleted"] is False
    assert {s["position"] for s in camp["streams"]} == {1, 2}
    stream2 = _stream_by_position(camp, 2)
    assert stream2["offers"][0]["offer_id"] == 18001
    assert stream2["offers"][0]["current_share"] == 100
    assert stream2["offers"][0]["synced_share"] == 100


def test_fetch_all_updates_clean_campaign_without_duplicating(client):
    fake = client.fake
    fake.live_campaigns = [{"id": 7001, "name": "KT Camp", "alias": "kt-camp"}]
    fake.live_campaign_streams[7001] = [
        {
            "id": 9102,
            "name": "S2",
            "position": 2,
            "schema": "landings",
            "offers": [{"offer_id": 18001, "share": 100}],
        }
    ]
    client.post("/api/v1/campaigns/fetch-all")

    # Server offer mix changes; a second Fetch All refreshes in place.
    fake.live_campaign_streams[7001] = [
        {
            "id": 9102,
            "name": "S2",
            "position": 2,
            "schema": "landings",
            "offers": [
                {"offer_id": 18001, "share": 60},
                {"offer_id": 18002, "share": 40},
            ],
        }
    ]
    summary = client.post("/api/v1/campaigns/fetch-all").json()
    assert summary["campaigns_fetched"] == 1
    assert summary["campaigns_skipped"] == 0

    rows = client.get("/api/v1/campaigns").json()
    assert len(rows) == 1  # updated, not duplicated
    stream2 = _stream_by_position(rows[0], 2)
    shares = {o["offer_id"]: o["current_share"] for o in stream2["offers"]}
    assert shares == {18001: 60, 18002: 40}


def test_fetch_all_skips_dirty_and_deleted_campaigns(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]
    stream2 = _stream_by_position(data, 2)

    # Push so the local campaign has a keitaro_id matching a server campaign.
    pushed = client.post(f"/api/v1/streams/{stream2['id']}/push").json()
    kt_campaign_id = pushed["keitaro_id"]
    kt_stream_id = _stream_by_position(pushed, 2)["keitaro_id"]

    # Make it dirty (unsaved local edit) and expose it on the "server".
    client.post(
        f"/api/v1/campaigns/{campaign_id}/streams/{stream2['id']}/offers",
        json={"offer_id": 18002},
    )
    fake.live_campaigns = [{"id": kt_campaign_id, "name": "KT", "alias": "kt"}]
    fake.live_campaign_streams[kt_campaign_id] = [
        {"id": kt_stream_id, "name": "S2", "position": 2, "schema": "landings",
         "offers": [{"offer_id": 18001, "share": 100}]}
    ]

    summary = client.post("/api/v1/campaigns/fetch-all").json()
    assert summary["campaigns_skipped"] == 1
    assert summary["campaigns_fetched"] == 0

    # The dirty draft was NOT overwritten: its local 18002 offer survives.
    persisted = _persisted(client, campaign_id)
    offer_ids = {o["offer_id"] for s in persisted["streams"] for o in s["offers"]}
    assert 18002 in offer_ids

    # Now flag pending-delete: also skipped.
    client.delete(f"/api/v1/campaigns/{campaign_id}")
    summary = client.post("/api/v1/campaigns/fetch-all").json()
    assert summary["campaigns_skipped"] == 1


def test_fetch_all_skips_campaign_that_404s_on_streams(client):
    fake = client.fake
    fake.live_campaigns = [
        {"id": 7001, "name": "Good", "alias": "good"},
        {"id": 7002, "name": "Gone", "alias": "gone"},
    ]
    fake.live_campaign_streams[7001] = [
        {"id": 9101, "name": "S1", "position": 1, "schema": "redirect", "offers": []}
    ]
    fake.notfound_campaign_streams = {7002}

    resp = client.post("/api/v1/campaigns/fetch-all")
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    # 7001 imported; 7002 skipped via 404 without raising.
    assert summary["campaigns_fetched"] == 1
    rows = client.get("/api/v1/campaigns").json()
    assert [c["keitaro_id"] for c in rows] == [7001]


def test_fetch_all_upstream_error_returns_502(client):
    fake = client.fake
    fake.raise_on_list_campaigns = True
    resp = client.post("/api/v1/campaigns/fetch-all")
    assert resp.status_code == 502, resp.text


# --------------------------------------------------------------------------- #
# D2: Push All rollback invariant (no partial commit on a mid-loop failure)
# --------------------------------------------------------------------------- #
def test_push_all_rolls_back_when_create_stream_fails(client):
    fake = client.fake
    data = _create_draft(client)
    campaign_id = data["id"]

    # Push All on a DRAFT: campaign create may succeed, but stream creation
    # fails -> 502 with no partial local commit.
    fake.raise_on_create_stream = True
    resp = client.post(f"/api/v1/campaigns/{campaign_id}/push")
    assert resp.status_code == 502, resp.text

    persisted = _persisted(client, campaign_id)
    assert persisted["keitaro_id"] is None
    for stream in persisted["streams"]:
        assert stream["keitaro_id"] is None
        assert stream["is_dirty"] is True


# --------------------------------------------------------------------------- #
# D3: draft per-stream push does NOT issue a redundant PUT (D1 fix). The draft
# path must only POST; a PUT failure must not be reachable on a fresh stream.
# --------------------------------------------------------------------------- #
def test_draft_per_stream_push_does_not_put(client):
    fake = client.fake
    data = _create_draft(client)
    stream2 = _stream_by_position(data, 2)

    # Even with update_stream armed to fail, a draft push succeeds because it
    # only POSTs (campaign + target stream) and never PUTs the fresh stream.
    fake.raise_on_update_stream = True
    resp = client.post(f"/api/v1/streams/{stream2['id']}/push")
    assert resp.status_code == 200, resp.text
    assert fake.updated_streams == []
    pushed_stream2 = _stream_by_position(resp.json(), 2)
    assert pushed_stream2["keitaro_id"] is not None
    assert pushed_stream2["is_dirty"] is False