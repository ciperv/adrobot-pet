import { useCallback, useEffect, useMemo, useState } from "react";
import {
  endpoints,
  type Campaign,
  type CreateCampaignPayload,
  type DomainRef,
  type GroupRef,
  type OfferRef,
  type StreamOffer,
  type TrafficSourceRef,
} from "./api";
import { ActivityLogProvider, useActivityLog } from "./store/ActivityLogContext";
import { TopBar, type ConnectionStatus } from "./components/TopBar";
import { NewCampaignCard } from "./components/NewCampaignCard";
import { CampaignSelector } from "./components/CampaignSelector";
import { ActivityConsole } from "./components/ActivityConsole";
import { StreamEditor } from "./components/StreamEditor";

function errorMessage(err: unknown): string {
  if (err instanceof Error) {
    return err.message;
  }
  return String(err);
}

function Workspace() {
  const { log } = useActivityLog();

  const [connection, setConnection] = useState<ConnectionStatus>("checking");

  const [offers, setOffers] = useState<OfferRef[]>([]);
  const [offersLoading, setOffersLoading] = useState(false);
  const [domains, setDomains] = useState<DomainRef[]>([]);
  const [groups, setGroups] = useState<GroupRef[]>([]);
  const [trafficSources, setTrafficSources] = useState<TrafficSourceRef[]>([]);

  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [campaignsLoading, setCampaignsLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const [creating, setCreating] = useState(false);
  const [fetching, setFetching] = useState(false);

  const checkHealth = useCallback(async () => {
    setConnection("checking");
    try {
      const res = await endpoints.health();
      // Backend returns 503 when the DB is down (fetch throws -> disconnected).
      // A 200 with a non-"ok" status (e.g. "degraded") must NOT show Connected.
      if (res.status === "ok") {
        setConnection("connected");
        log("API health check OK — connected", "success");
      } else {
        setConnection("disconnected");
        log(`API health degraded — status: ${res.status}`, "error");
      }
    } catch (err) {
      setConnection("disconnected");
      log(`API health check failed — ${errorMessage(err)}`, "error");
    }
  }, [log]);

  const loadCampaigns = useCallback(
    async (selectId?: number) => {
      setCampaignsLoading(true);
      try {
        const list = await endpoints.campaigns();
        setCampaigns(list);
        log(`Loaded ${list.length} campaign(s)`, "info");
        setSelectedId((prev) => {
          if (selectId != null) {
            return selectId;
          }
          if (prev != null && list.some((c) => c.id === prev)) {
            return prev;
          }
          return list[0]?.id ?? null;
        });
      } catch (err) {
        log(`Failed to load campaigns — ${errorMessage(err)}`, "error");
      } finally {
        setCampaignsLoading(false);
      }
    },
    [log],
  );

  const loadReferences = useCallback(async () => {
    setOffersLoading(true);
    try {
      const [offerList, domainList, groupList, sourceList] = await Promise.all([
        endpoints.offers(),
        endpoints.domains(),
        endpoints.groups(),
        endpoints.trafficSources(),
      ]);
      setOffers(offerList);
      setDomains(domainList);
      setGroups(groupList);
      setTrafficSources(sourceList);
      log(
        `Loaded references — ${offerList.length} offers, ${domainList.length} domains, ${groupList.length} groups, ${sourceList.length} sources`,
        "muted",
      );
    } catch (err) {
      log(`Failed to load Keitaro references — ${errorMessage(err)}`, "error");
    } finally {
      setOffersLoading(false);
    }
  }, [log]);

  useEffect(() => {
    void checkHealth();
    void loadReferences();
    void loadCampaigns();
  }, [checkHealth, loadReferences, loadCampaigns]);

  const selectedCampaign = useMemo(
    () => campaigns.find((c) => c.id === selectedId) ?? null,
    [campaigns, selectedId],
  );

  const handleCreate = useCallback(
    async (payload: CreateCampaignPayload) => {
      setCreating(true);
      log(`Creating campaign "${payload.name}" (geo: ${payload.geo})…`, "info");
      try {
        const created = await endpoints.createCampaign(payload);
        log(
          `Campaign "${created.name}" created (KT #${created.keitaro_id})`,
          "success",
        );
        await loadCampaigns(created.id);
      } catch (err) {
        log(`Failed to create campaign — ${errorMessage(err)}`, "error");
      } finally {
        setCreating(false);
      }
    },
    [log, loadCampaigns],
  );

  const handleFetchStreams = useCallback(async () => {
    if (selectedId == null) {
      return;
    }
    const campaign = campaigns.find((c) => c.id === selectedId);
    if (!campaign) {
      return;
    }
    setFetching(true);
    log(`Fetching streams from KT for "${campaign.name}"…`, "info");
    try {
      await endpoints.fetchStreams(campaign.keitaro_id);
      log(`Streams fetched for "${campaign.name}"`, "success");
      await loadCampaigns(selectedId);
    } catch (err) {
      // Fetch endpoint may not be available yet; surface but keep UI usable.
      log(`Fetch streams failed — ${errorMessage(err)}`, "error");
    } finally {
      setFetching(false);
    }
  }, [selectedId, campaigns, log, loadCampaigns]);

  // Cycle 1: editor actions are visual-only and logged. Full weight math and
  // two-way sync are wired in Cycle 2.
  const handleShareChange = useCallback(
    (offer: StreamOffer, share: number) => {
      log(
        `Set share of "${offer.offer_name}" to ${share}% (editor wiring: Cycle 2)`,
        "muted",
      );
    },
    [log],
  );

  const handleTogglePin = useCallback(
    (offer: StreamOffer) => {
      log(
        `${offer.is_pinned ? "Unpin" : "Pin"} "${offer.offer_name}" (editor wiring: Cycle 2)`,
        "muted",
      );
    },
    [log],
  );

  const handleRemove = useCallback(
    (offer: StreamOffer) => {
      log(`Remove "${offer.offer_name}" (editor wiring: Cycle 2)`, "muted");
    },
    [log],
  );

  const handleBringBack = useCallback(
    (offer: StreamOffer) => {
      log(`Bring back "${offer.offer_name}" (editor wiring: Cycle 2)`, "muted");
    },
    [log],
  );

  const handlePush = useCallback(
    (streamId: number) => {
      log(`Push stream #${streamId} to KT (editor wiring: Cycle 2)`, "muted");
    },
    [log],
  );

  const handleCancel = useCallback(
    (streamId: number) => {
      log(`Cancel changes on stream #${streamId} (editor wiring: Cycle 2)`, "muted");
    },
    [log],
  );

  return (
    <div className="flex h-screen flex-col bg-page text-gray-200">
      <TopBar status={connection} />

      <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-[35fr_65fr]">
        <div className="flex min-h-0 flex-col gap-4">
          <NewCampaignCard
            offers={offers}
            offersLoading={offersLoading}
            domains={domains}
            groups={groups}
            trafficSources={trafficSources}
            creating={creating}
            onCreate={handleCreate}
          />
          <CampaignSelector
            campaigns={campaigns}
            loading={campaignsLoading}
            selectedId={selectedId}
            onSelect={setSelectedId}
            onFetch={handleFetchStreams}
            fetching={fetching}
          />
          <ActivityConsole />
        </div>

        <div className="flex min-h-0 flex-col">
          <StreamEditor
            campaign={selectedCampaign}
            onShareChange={handleShareChange}
            onTogglePin={handleTogglePin}
            onRemove={handleRemove}
            onBringBack={handleBringBack}
            onPush={handlePush}
            onCancel={handleCancel}
          />
        </div>
      </main>
    </div>
  );
}

export default function App() {
  return (
    <ActivityLogProvider>
      <Workspace />
    </ActivityLogProvider>
  );
}