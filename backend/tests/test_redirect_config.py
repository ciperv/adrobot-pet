"""Integration tests for the redirect-stream configuration.

These lock in that the redirect target travels to Keitaro as ``action_payload``
(a plain URL string) — not the old ``action_options`` — and that the country
filter comes from the stream's own ``geo_filters``:

* Creating a campaign with ``redirect_url`` + ``geo`` persists both on Stream 1
  and, on push, the fake receives ``POST /streams`` with
  ``action_payload == <url>`` and a country *accept* filter equal to the geo list.
* ``PATCH /streams/{id}`` edits the redirect config, marks the stream dirty, and
  the next push sends the updated ``action_payload`` + filters.
"""

from __future__ import annotations

from typing import Any


def _create_draft(
    client,
    *,
    name: str = "My Campaign",
    geo: str = "MX,AU",
    offer_id: int = 18001,
    redirect_url: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name, "geo": geo, "offer_id": offer_id}
    if redirect_url is not None:
        body["redirect_url"] = redirect_url
    resp = client.post("/api/v1/campaigns", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _stream_by_position(campaign: dict[str, Any], position: int) -> dict[str, Any]:
    return next(s for s in campaign["streams"] if s["position"] == position)


def test_create_persists_redirect_config_and_push_sends_action_payload(client):
    fake = client.fake
    data = _create_draft(
        client,
        geo="MX,AU,RO",
        redirect_url="https://example.com/landing",
    )

    # Stream 1 persisted the chosen redirect URL + geo CSV.
    stream1 = _stream_by_position(data, 1)
    assert stream1["schema"] == "redirect"
    assert stream1["redirect_url"] == "https://example.com/landing"
    assert stream1["geo_filters"] == "MX,AU,RO"

    # Pushing Stream 1 (draft campaign) POSTs the redirect stream with the URL
    # in ``action_payload`` and a country accept filter from the geo.
    resp = client.post(f"/api/v1/streams/{stream1['id']}/push")
    assert resp.status_code == 200, resp.text

    assert len(fake.created_streams) == 1
    payload = fake.created_streams[0]
    assert payload["schema"] == "redirect"
    assert payload["action_payload"] == "https://example.com/landing"
    assert "action_options" not in payload
    assert payload["filters"] == [
        {"name": "country", "mode": "accept", "payload": ["MX", "AU", "RO"]}
    ]


def test_patch_stream_config_marks_dirty_and_push_sends_update(client):
    fake = client.fake
    data = _create_draft(client)  # default redirect URL + geo "MX,AU"
    stream1 = _stream_by_position(data, 1)

    # Materialise the campaign + Stream 1 on the (fake) server first.
    first = client.post(f"/api/v1/streams/{stream1['id']}/push")
    assert first.status_code == 200, first.text
    assert len(fake.created_streams) == 1

    # Edit the redirect config: stream goes dirty, values persist.
    patch = client.patch(
        f"/api/v1/streams/{stream1['id']}",
        json={
            "redirect_url": "https://patched.example/x",
            "geo_filters": "DE,FR",
        },
    )
    assert patch.status_code == 200, patch.text
    patched = _stream_by_position(patch.json(), 1)
    assert patched["is_dirty"] is True
    assert patched["redirect_url"] == "https://patched.example/x"
    assert patched["geo_filters"] == "DE,FR"

    # The next push (PUT, stream already on server) sends the updated config.
    resp = client.post(f"/api/v1/streams/{stream1['id']}/push")
    assert resp.status_code == 200, resp.text
    assert len(fake.updated_streams) == 1
    _stream_id, payload = fake.updated_streams[0]
    assert payload["action_payload"] == "https://patched.example/x"
    assert payload["filters"] == [
        {"name": "country", "mode": "accept", "payload": ["DE", "FR"]}
    ]
    assert _stream_by_position(resp.json(), 1)["is_dirty"] is False


def test_redirect_push_falls_back_to_default_url_and_campaign_geo(client):
    fake = client.fake
    # No redirect_url supplied -> service default; geo drives the filter.
    data = _create_draft(client, geo="MX,AU")
    stream1 = _stream_by_position(data, 1)
    assert stream1["redirect_url"] == "https://google.com"
    assert stream1["geo_filters"] == "MX,AU"

    client.post(f"/api/v1/streams/{stream1['id']}/push")
    payload = fake.created_streams[0]
    assert payload["action_payload"] == "https://google.com"
    assert payload["filters"] == [
        {"name": "country", "mode": "accept", "payload": ["MX", "AU"]}
    ]