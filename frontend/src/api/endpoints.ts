import { api } from "./client";
import type {
  Campaign,
  CreateCampaignPayload,
  DomainRef,
  GroupRef,
  HealthResponse,
  OfferRef,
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

  fetchStreams: (keitaroCampaignId: number) =>
    api.post<Campaign>(
      `/api/v1/campaigns/${keitaroCampaignId}/fetch-streams`,
      {},
    ),
};