// Domain types mirrored from the backend (see AGENTS.md section 2).

export type OfferStatus = "active" | "removed";

export interface Campaign {
  id: number;
  // `null` for a local draft that has not been materialised on Keitaro yet.
  keitaro_id: number | null;
  name: string;
  alias: string | null;
  geo: string[];
  domain_id: number | null;
  group_id: number | null;
  traffic_source_id: number | null;
  created_at: string;
  // `true` once the campaign is marked for deletion locally (PENDING DELETE).
  // It is removed from Keitaro only after a "Push All to KT".
  is_deleted: boolean;
  streams?: Stream[];
}

export interface Stream {
  id: number;
  campaign_id: number;
  // `null` for a draft stream not yet pushed to Keitaro.
  keitaro_id: number | null;
  name: string;
  position: number;
  schema: string;
  is_dirty: boolean;
  // Redirect target URL for a `redirect` stream (null until set / on landings).
  redirect_url: string | null;
  // Comma-separated country codes filter for a `redirect` stream (or null).
  geo_filters: string | null;
  offers?: StreamOffer[];
}

export interface StreamOffer {
  id: number;
  stream_id: number;
  offer_id: number;
  offer_name: string;
  current_share: number;
  synced_share: number;
  is_pinned: boolean;
  status: OfferStatus;
  synced_status: OfferStatus | null;
}

// Reference (справочник) payloads proxied from Keitaro.
export interface OfferRef {
  id: number;
  name: string;
}

export interface DomainRef {
  id: number;
  name: string;
}

export interface GroupRef {
  id: number;
  name: string;
}

export interface TrafficSourceRef {
  id: number;
  name: string;
}

export interface CreateCampaignPayload {
  name: string;
  geo: string;
  offer_id: number;
  domain_id?: number;
  group_id?: number;
  traffic_source_id?: number;
  // Redirect target for the stream-1 redirect (defaults to https://google.com).
  redirect_url?: string;
}

// Body for `PATCH /api/v1/streams/{streamId}` — updates the redirect stream's
// target URL and/or country filter, marking the stream dirty.
export interface UpdateStreamConfigPayload {
  redirect_url?: string;
  geo_filters?: string;
}

export interface OfferUpdatePayload {
  current_share?: number;
  is_pinned?: boolean;
}

export interface HealthResponse {
  status: string;
}

// Response of a campaign-level or stream-level cancel / fetch-streams call.
// Either the full updated campaign, or a `deleted` marker when the campaign was
// a never-pushed local draft (discarded) OR no longer exists in Keitaro (404).
export type CancelCampaignResponse =
  | Campaign
  | { detail: string; deleted: true };

// Type guard for the `{ deleted: true }` marker.
export function isDeletedResponse(
  res: CancelCampaignResponse | null | undefined,
): res is { detail: string; deleted: true } {
  return (
    res != null &&
    typeof res === "object" &&
    "deleted" in res &&
    (res as { deleted: unknown }).deleted === true
  );
}

// Response of `POST /api/v1/campaigns/fetch-all` (Fetch All from Keitaro).
export interface FetchAllResponse {
  campaigns_fetched: number;
  streams_fetched: number;
  campaigns_skipped: number;
}