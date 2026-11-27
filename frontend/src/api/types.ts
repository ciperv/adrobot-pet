// Domain types mirrored from the backend (see AGENTS.md section 2).

export type OfferStatus = "active" | "removed";

export interface Campaign {
  id: number;
  keitaro_id: number;
  name: string;
  alias: string | null;
  geo: string[];
  domain_id: number | null;
  group_id: number | null;
  traffic_source_id: number | null;
  created_at: string;
  streams?: Stream[];
}

export interface Stream {
  id: number;
  campaign_id: number;
  keitaro_id: number;
  name: string;
  position: number;
  schema: string;
  is_dirty: boolean;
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
}

export interface OfferUpdatePayload {
  current_share?: number;
  is_pinned?: boolean;
}

export interface HealthResponse {
  status: string;
}