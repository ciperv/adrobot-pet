import { api, asArray } from "./client";
import type {
  Campaign,
  CancelCampaignResponse,
  CreateCampaignPayload,
  DomainRef,
  FetchAllResponse,
  GroupRef,
  HealthResponse,
  OfferRef,
  OfferUpdatePayload,
  TrafficSourceRef,
  UpdateStreamConfigPayload,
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
  // Update a redirect stream's target URL / country filter (marks it dirty).
  updateStreamConfig: (streamId: number, body: UpdateStreamConfigPayload) =>
    api.patch<Campaign>(`/api/v1/streams/${streamId}`, body),
  // Campaign-level discard. Returns the updated campaign, or `{ deleted: true }`
  // when a never-pushed local draft campaign was discarded entirely.
  cancelCampaign: (campaignId: number) =>
    api.post<CancelCampaignResponse>(
      `/api/v1/campaigns/${campaignId}/cancel`,
      {},
    ),

  // Push the whole campaign (materialise a draft + push all dirty streams, or
  // flush a pending delete to Keitaro). Returns the updated campaign, or
  // `{ deleted: true }` when the campaign no longer exists.
  pushAll: (campaignId: number) =>
    api.post<CancelCampaignResponse>(`/api/v1/campaigns/${campaignId}/push`, {}),

  // Mark a campaign for deletion locally (PENDING DELETE). A pushed campaign
  // returns the updated campaign (`is_deleted: true`); a never-pushed draft is
  // removed immediately and returns `{ deleted: true }`.
  deleteCampaign: (campaignId: number) =>
    api.del<CancelCampaignResponse>(`/api/v1/campaigns/${campaignId}`),

  // Fetch every Keitaro campaign + its streams into the local DB.
  fetchAll: () =>
    api.post<FetchAllResponse>("/api/v1/campaigns/fetch-all", {}),
};