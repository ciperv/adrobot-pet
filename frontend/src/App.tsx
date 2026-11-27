import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  endpoints,
  isDeletedResponse,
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

// Turn any thrown value into a clear, user-friendly message for the activity
// console. ApiError already carries the backend `detail` (extracted in the API
// client); network failures surface as TypeError from fetch.
function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message.trim() !== "" ? err.message : `HTTP ${err.status}`;
  }
  if (err instanceof TypeError) {
    return "Network error — could not reach the backend";
  }
  if (err instanceof Error && err.message.trim() !== "") {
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

  // Tracks in-flight editor mutations by a stable key (e.g. `push:3`,
  // `share:7`) so the matching button/input can be disabled while its request
  // is running. This prevents double-submits across every operation.
  const [pending, setPending] = useState<Set<string>>(() => new Set());
  const isPending = useCallback(
    (key: string) => pending.has(key),
    [pending],
  );
  const runPending = useCallback(
    async (key: string, fn: () => Promise<void>) => {
      setPending((prev) => {
        const next = new Set(prev);
        next.add(key);
        return next;
      });
      try {
        await fn();
      } finally {
        setPending((prev) => {
          if (!prev.has(key)) {
            return prev;
          }
          const next = new Set(prev);
          next.delete(key);
          return next;
        });
      }
    },
    [],
  );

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

  // Replace (or insert) a campaign in local state from a server response so the
  // UI always reflects backend truth (shares already recalculated server-side).
  const applyCampaign = useCallback((updated: Campaign) => {
    setCampaigns((prev) => {
      const idx = prev.findIndex((c) => c.id === updated.id);
      if (idx === -1) {
        return [...prev, updated];
      }
      const next = prev.slice();
      next[idx] = updated;
      return next;
    });
  }, []);

  const handleCreate = useCallback(
    async (payload: CreateCampaignPayload) => {
      setCreating(true);
      log(`Creating campaign "${payload.name}" (geo: ${payload.geo})…`, "info");
      try {
        const created = await endpoints.createCampaign(payload);
        // Local-first: the backend returns a DRAFT (keitaro_id == null). Open it
        // in the editor immediately so the two draft streams show right away,
        // then reconcile with the freshly reloaded list.
        applyCampaign(created);
        setSelectedId(created.id);
        const ktLabel =
          created.keitaro_id == null ? "DRAFT" : `KT #${created.keitaro_id}`;
        log(
          `Campaign "${created.name}" created as ${ktLabel} — local draft, not yet on Keitaro`,
          "success",
        );
        await loadCampaigns(created.id);
      } catch (err) {
        log(`Failed to create campaign — ${errorMessage(err)}`, "error");
      } finally {
        setCreating(false);
      }
    },
    [log, loadCampaigns, applyCampaign],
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
      const updated = await endpoints.fetchStreams(campaign.id);
      if (isDeletedResponse(updated)) {
        log(updated.detail, "error");
        setSelectedId(null);
        await loadCampaigns();
        return;
      }
      applyCampaign(updated);
      log(
        `Streams fetched for "${campaign.name}" — ${(updated.streams ?? []).length} stream(s)`,
        "success",
      );
    } catch (err) {
      log(`Fetch streams failed — ${errorMessage(err)}`, "error");
    } finally {
      setFetching(false);
    }
  }, [selectedId, campaigns, log, applyCampaign, loadCampaigns]);

  const handleAddOffer = useCallback(
    async (streamId: number, offer: OfferRef): Promise<boolean> => {
      if (selectedId == null) {
        return false;
      }
      let ok = false;
      await runPending(`add:${streamId}`, async () => {
        log(`Adding offer "${offer.name}" (#${offer.id}) to stream #${streamId}…`, "info");
        try {
          const updated = await endpoints.addOffer(
            selectedId,
            streamId,
            offer.id,
            offer.name,
          );
          applyCampaign(updated);
          log(`Offer "${offer.name}" added to stream #${streamId}`, "success");
          ok = true;
        } catch (err) {
          log(`Add offer failed — ${errorMessage(err)}`, "error");
        }
      });
      return ok;
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handleShareChange = useCallback(
    async (offer: StreamOffer, share: number) => {
      if (selectedId == null) {
        return;
      }
      await runPending(`share:${offer.id}`, async () => {
        log(`Setting "${offer.offer_name}" share to ${share}%…`, "info");
        try {
          const updated = await endpoints.updateOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
            { current_share: share },
          );
          applyCampaign(updated);
          log(`Share of "${offer.offer_name}" set to ${share}%`, "success");
        } catch (err) {
          log(`Share change failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handleTogglePin = useCallback(
    async (offer: StreamOffer) => {
      if (selectedId == null) {
        return;
      }
      const nextPinned = !offer.is_pinned;
      await runPending(`pin:${offer.id}`, async () => {
        log(
          `${nextPinned ? "Pinning" : "Unpinning"} "${offer.offer_name}"…`,
          "info",
        );
        try {
          const updated = await endpoints.updateOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
            { is_pinned: nextPinned },
          );
          applyCampaign(updated);
          log(
            `"${offer.offer_name}" ${nextPinned ? "pinned" : "unpinned"}`,
            "success",
          );
        } catch (err) {
          log(`Pin toggle failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handleRemove = useCallback(
    async (offer: StreamOffer) => {
      if (selectedId == null) {
        return;
      }
      await runPending(`remove:${offer.id}`, async () => {
        log(`Removing "${offer.offer_name}" from stream #${offer.stream_id}…`, "info");
        try {
          const updated = await endpoints.removeOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
          );
          applyCampaign(updated);
          log(`"${offer.offer_name}" removed`, "success");
        } catch (err) {
          log(`Remove failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handleBringBack = useCallback(
    async (offer: StreamOffer) => {
      if (selectedId == null) {
        return;
      }
      await runPending(`bringback:${offer.id}`, async () => {
        log(`Bringing back "${offer.offer_name}"…`, "info");
        try {
          const updated = await endpoints.bringBackOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
          );
          applyCampaign(updated);
          log(`"${offer.offer_name}" brought back`, "success");
        } catch (err) {
          log(`Bring back failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handlePush = useCallback(
    async (streamId: number) => {
      await runPending(`push:${streamId}`, async () => {
        log(`Pushing stream #${streamId} to KT…`, "info");
        try {
          const updated = await endpoints.pushStream(streamId);
          applyCampaign(updated);
          log(`Stream #${streamId} pushed to KT`, "success");
        } catch (err) {
          log(`Push failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending],
  );

  const handleCancel = useCallback(
    async (streamId: number) => {
      await runPending(`cancel:${streamId}`, async () => {
        log(`Reverting stream #${streamId} from Keitaro server…`, "info");
        try {
          const updated = await endpoints.cancelStream(streamId);
          if (isDeletedResponse(updated)) {
            log(updated.detail, "error");
            setSelectedId(null);
            await loadCampaigns();
            return;
          }
          applyCampaign(updated);
          const remaining = (updated.streams ?? []).length;
          log(
            `Stream #${streamId} reverted — campaign now has ${remaining} stream(s) in sync with Keitaro`,
            "success",
          );
        } catch (err) {
          log(`Cancel failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending, loadCampaigns],
  );

  // Campaign-level discard (right column header). Enabled for a dirty draft
  // (keitaro_id == null) or when any stream is_dirty. A never-pushed draft is
  // discarded entirely (deleted:true) → clear selection + reload; otherwise the
  // backend returns the refreshed campaign to apply in place.
  const handleCancelCampaign = useCallback(
    async (campaign: Campaign) => {
      await runPending(`cancelCampaign:${campaign.id}`, async () => {
        const isDraft = campaign.keitaro_id == null;
        log(
          isDraft
            ? `Discarding draft campaign "${campaign.name}"… (no KT push yet)`
            : `Reverting campaign "${campaign.name}" from Keitaro server…`,
          "info",
        );
        try {
          const res = await endpoints.cancelCampaign(campaign.id);
          if (isDeletedResponse(res)) {
            log(
              `Draft campaign "${campaign.name}" discarded (never pushed to Keitaro)`,
              "success",
            );
            setSelectedId(null);
            await loadCampaigns();
            return;
          }
          applyCampaign(res);
          const remaining = (res.streams ?? []).length;
          log(
            `Campaign "${campaign.name}" reverted — ${remaining} stream(s) now in sync with Keitaro`,
            "success",
          );
        } catch (err) {
          log(`Discard changes failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending, loadCampaigns],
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
            isDraft={selectedCampaign?.keitaro_id == null}
            onSelect={setSelectedId}
            onFetch={handleFetchStreams}
            fetching={fetching}
          />
          <ActivityConsole />
        </div>

        <div className="flex min-h-0 flex-col">
          <StreamEditor
            campaign={selectedCampaign}
            offers={offers}
            offersLoading={offersLoading}
            isPending={isPending}
            onAddOffer={handleAddOffer}
            onShareChange={handleShareChange}
            onTogglePin={handleTogglePin}
            onRemove={handleRemove}
            onBringBack={handleBringBack}
            onPush={handlePush}
            onCancel={handleCancel}
            onCancelCampaign={handleCancelCampaign}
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