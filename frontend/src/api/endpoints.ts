import { api, asArray } from "./client";
import type {
  Campaign,
  CancelCampaignResponse,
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

  offers: async () =>
    asArray<OfferRef>(await api.get<unknown>("/api/v1/keitaro/offers")),
  domains: async () =>
    asArray<DomainRef>(await api.get<unknown>("/api/v1/keitaro/domains")),
  groups: async () =>
    asArray<GroupRef>(await api.get<unknown>("/api/v1/keitaro/groups")),
  trafficSources: async () =>
    asArray<TrafficSourceRef>(
      await api.get<unknown>("/api/v1/keitaro/traffic_sources"),
    ),

  campaigns: async () =>
    asArray<Campaign>(await api.get<unknown>("/api/v1/campaigns")),
  createCampaign: (payload: CreateCampaignPayload) =>
    api.post<Campaign>("/api/v1/campaigns", payload),

  fetchStreams: (campaignId: number) =>
    api.post<CancelCampaignResponse>(
      `/api/v1/campaigns/${campaignId}/fetch-streams`,
      {},
    ),

  // Editor mutations. All return the updated campaign (with nested
  // streams + offers) so the UI can reflect server truth.
  addOffer: (
    campaignId: number,
    streamId: number,
    offerId: number,
    offerName?: string,
  ) =>
    api.post<Campaign>(
      `/api/v1/campaigns/${campaignId}/streams/${streamId}/offers`,
      { offer_id: offerId, offer_name: offerName ?? null },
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
    api.post<CancelCampaignResponse>(`/api/v1/streams/${streamId}/cancel`, {}),
  // Campaign-level discard. Returns the updated campaign, or `{ deleted: true }`
  // when a never-pushed local draft campaign was discarded entirely.
  cancelCampaign: (campaignId: number) =>
    api.post<CancelCampaignResponse>(
      `/api/v1/campaigns/${campaignId}/cancel`,
      {},
    ),
};