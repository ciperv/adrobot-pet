import { api } from "./client";
import type {
  Campaign,
  CreateCampaignPayload,
  DomainRef,
  GroupRef,
  HealthResponse,
  OfferRef,
  OfferUpdatePayload,
  TrafficSourceRef,
} from "./types";

export const endpoints = {
  health: () => api.get<HealthResponse>("/api/v1/health"),

  offers: () => api.get<OfferRef[]>("/api/v1/keitaro/offers"),
  domains: () => api.get<DomainRef[]>("/api/v1/keitaro/domains"),
  groups: () => api.get<GroupRef[]>("/api/v1/keitaro/groups"),
  trafficSources: () =>
    api.get<TrafficSourceRef[]>("/api/v1/keitaro/traffic_sources"),

  campaigns: () => api.get<Campaign[]>("/api/v1/campaigns"),
  createCampaign: (payload: CreateCampaignPayload) =>
    api.post<Campaign>("/api/v1/campaigns", payload),

  fetchStreams: (campaignId: number) =>
    api.post<Campaign>(
      `/api/v1/campaigns/${campaignId}/fetch-streams`,
      {},
    ),

  // Editor mutations. All return the updated campaign (with nested
  // streams + offers) so the UI can reflect server truth.
  addOffer: (campaignId: number, streamId: number, offerId: number) =>
    api.post<Campaign>(
      `/api/v1/campaigns/${campaignId}/streams/${streamId}/offers`,
      { offer_id: offerId },
    ),
  removeOffer: (campaignId: number, streamId: number, offerId: number) =>
    api.post<Campaign>(
      `/api/v1/campaigns/${campaignId}/streams/${streamId}/offers/${offerId}/remove`,
      {},
    ),
  bringBackOffer: (campaignId: number, streamId: number, offerId: number) =>
    api.post<Campaign>(
      `/api/v1/campaigns/${campaignId}/streams/${streamId}/offers/${offerId}/bring-back`,
      {},
    ),
  updateOffer: (
    campaignId: number,
    streamId: number,
    offerId: number,
    body: OfferUpdatePayload,
  ) =>
    api.patch<Campaign>(
      `/api/v1/campaigns/${campaignId}/streams/${streamId}/offers/${offerId}`,
      body,
    ),
  pushStream: (streamId: number) =>
    api.post<Campaign>(`/api/v1/streams/${streamId}/push`, {}),
  cancelStream: (streamId: number) =>
    api.post<Campaign>(`/api/v1/streams/${streamId}/cancel`, {}),
};