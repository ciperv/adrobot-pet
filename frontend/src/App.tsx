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
  type Stream,
  type StreamOffer,
  type TrafficSourceRef,
  type UpdateStreamConfigPayload,
} from "./api";
import { ActivityLogProvider, useActivityLog } from "./store/ActivityLogContext";
import { TopBar, type ConnectionStatus } from "./components/TopBar";
import { NewCampaignCard } from "./components/NewCampaignCard";
import { CampaignSelector } from "./components/CampaignSelector";
import { ActivityConsole } from "./components/ActivityConsole";
import { StreamEditor } from "./components/StreamEditor";
import { ConfirmModal } from "./components/ConfirmModal";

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

// Human-friendly stream label for the activity console. Replaces the internal
// local `stream.id` with the stream name, position and Keitaro id (or DRAFT).
function streamLabel(stream: Stream): string {
  const kt =
    stream.keitaro_id == null ? "DRAFT" : `KT #${stream.keitaro_id}`;
  return `"${stream.name}" (POS ${stream.position}, ${kt})`;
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
  const [fetchingAll, setFetchingAll] = useState(false);

  // Campaign queued in the delete-confirmation modal (null = closed).
  const [deleteTarget, setDeleteTarget] = useState<Campaign | null>(null);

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

  // Fetch every Keitaro campaign + its streams into the local DB, then reload.
  const handleFetchAll = useCallback(async () => {
    setFetchingAll(true);
    log("Fetching all campaigns and streams from Keitaro…", "info");
    try {
      const res = await endpoints.fetchAll();
      let msg = `Fetched ${res.campaigns_fetched} campaign(s) and ${res.streams_fetched} stream(s) from Keitaro`;
      if (res.campaigns_skipped > 0) {
        msg += ` — ${res.campaigns_skipped} campaign(s) skipped`;
      }
      log(msg, "success");
      await loadCampaigns();
    } catch (err) {
      log(`Fetch all failed — ${errorMessage(err)}`, "error");
    } finally {
      setFetchingAll(false);
    }
  }, [log, loadCampaigns]);

  const handleAddOffer = useCallback(
    async (stream: Stream, offer: OfferRef): Promise<boolean> => {
      if (selectedId == null) {
        return false;
      }
      const label = streamLabel(stream);
      let ok = false;
      await runPending(`add:${stream.id}`, async () => {
        log(`Adding offer "${offer.name}" (#${offer.id}) to ${label}…`, "info");
        try {
          const updated = await endpoints.addOffer(
            selectedId,
            stream.id,
            offer.id,
            offer.name,
          );
          applyCampaign(updated);
          log(`Offer "${offer.name}" added to ${label}`, "success");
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
    async (stream: Stream, offer: StreamOffer, share: number) => {
      if (selectedId == null) {
        return;
      }
      const label = streamLabel(stream);
      await runPending(`share:${offer.id}`, async () => {
        log(`Setting "${offer.offer_name}" share to ${share}% on ${label}…`, "info");
        try {
          const updated = await endpoints.updateOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
            { current_share: share },
          );
          applyCampaign(updated);
          log(`Share of "${offer.offer_name}" set to ${share}% on ${label}`, "success");
        } catch (err) {
          log(`Share change failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handleTogglePin = useCallback(
    async (stream: Stream, offer: StreamOffer) => {
      if (selectedId == null) {
        return;
      }
      const label = streamLabel(stream);
      const nextPinned = !offer.is_pinned;
      await runPending(`pin:${offer.id}`, async () => {
        log(
          `${nextPinned ? "Pinning" : "Unpinning"} "${offer.offer_name}" on ${label}…`,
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
            `"${offer.offer_name}" ${nextPinned ? "pinned" : "unpinned"} on ${label}`,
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
    async (stream: Stream, offer: StreamOffer) => {
      if (selectedId == null) {
        return;
      }
      const label = streamLabel(stream);
      await runPending(`remove:${offer.id}`, async () => {
        log(`Removing "${offer.offer_name}" from ${label}…`, "info");
        try {
          const updated = await endpoints.removeOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
          );
          applyCampaign(updated);
          log(`"${offer.offer_name}" removed from ${label}`, "success");
        } catch (err) {
          log(`Remove failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  const handleBringBack = useCallback(
    async (stream: Stream, offer: StreamOffer) => {
      if (selectedId == null) {
        return;
      }
      const label = streamLabel(stream);
      await runPending(`bringback:${offer.id}`, async () => {
        log(`Bringing back "${offer.offer_name}" on ${label}…`, "info");
        try {
          const updated = await endpoints.bringBackOffer(
            selectedId,
            offer.stream_id,
            offer.offer_id,
          );
          applyCampaign(updated);
          log(`"${offer.offer_name}" brought back on ${label}`, "success");
        } catch (err) {
          log(`Bring back failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [selectedId, log, applyCampaign, runPending],
  );

  // Update a redirect stream's target URL / country filter. The backend marks
  // the stream dirty; Push to KT / Push All then syncs it, Cancel reverts.
  const handleUpdateStreamConfig = useCallback(
    async (stream: Stream, body: UpdateStreamConfigPayload) => {
      const label = streamLabel(stream);
      await runPending(`config:${stream.id}`, async () => {
        log(`Updating redirect config for ${label}…`, "info");
        try {
          const updated = await endpoints.updateStreamConfig(stream.id, body);
          applyCampaign(updated);
          log(`Redirect config updated for ${label}`, "success");
        } catch (err) {
          log(`Update config failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending],
  );

  const handlePush = useCallback(
    async (stream: Stream) => {
      const label = streamLabel(stream);
      await runPending(`push:${stream.id}`, async () => {
        log(`Pushing ${label} to KT…`, "info");
        try {
          const updated = await endpoints.pushStream(stream.id);
          applyCampaign(updated);
          log(`${label} pushed to KT`, "success");
        } catch (err) {
          log(`Push failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending],
  );

  const handleCancel = useCallback(
    async (stream: Stream) => {
      const label = streamLabel(stream);
      await runPending(`cancel:${stream.id}`, async () => {
        log(`Reverting ${label} from Keitaro server…`, "info");
        try {
          const updated = await endpoints.cancelStream(stream.id);
          if (isDeletedResponse(updated)) {
            log(updated.detail, "error");
            setSelectedId(null);
            await loadCampaigns();
            return;
          }
          applyCampaign(updated);
          const remaining = (updated.streams ?? []).length;
          log(
            `${label} reverted — campaign now has ${remaining} stream(s) in sync with Keitaro`,
            "success",
          );
        } catch (err) {
          log(`Cancel failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending, loadCampaigns],
  );

  // Push All (right column header). Materialises a draft / flushes every dirty
  // stream, or pushes a pending delete to Keitaro. A `{ deleted: true }` result
  // means the campaign vanished → clear selection + reload; otherwise apply the
  // returned campaign in place.
  const handlePushAll = useCallback(
    async (campaign: Campaign) => {
      await runPending(`pushAll:${campaign.id}`, async () => {
        log(`Pushing all streams of "${campaign.name}" to KT…`, "info");
        try {
          const res = await endpoints.pushAll(campaign.id);
          if (isDeletedResponse(res)) {
            log(res.detail, "error");
            setSelectedId(null);
            await loadCampaigns();
            return;
          }
          applyCampaign(res);
          log(
            `Campaign "${campaign.name}" pushed to KT — ${(res.streams ?? []).length} stream(s) in sync`,
            "success",
          );
        } catch (err) {
          log(`Push all failed — ${errorMessage(err)}`, "error");
        }
      });
    },
    [log, applyCampaign, runPending, loadCampaigns],
  );

  // Delete (custom modal confirm). A pushed campaign returns the updated
  // campaign now marked `is_deleted` (PENDING DELETE); a never-pushed draft is
  // removed immediately (`deleted: true`) → clear selection + reload.
  const handleDeleteCampaign = useCallback(
    async (campaign: Campaign) => {
      await runPending(`deleteCampaign:${campaign.id}`, async () => {
        log(`Deleting campaign "${campaign.name}"…`, "info");
        try {
          const res = await endpoints.deleteCampaign(campaign.id);
          if (isDeletedResponse(res)) {
            log(
              `Draft campaign "${campaign.name}" deleted (never pushed to Keitaro)`,
              "success",
            );
            setDeleteTarget(null);
            setSelectedId(null);
            await loadCampaigns();
            return;
          }
          applyCampaign(res);
          log(
            `Campaign "${campaign.name}" marked PENDING DELETE — push all to remove it from Keitaro`,
            "success",
          );
          setDeleteTarget(null);
        } catch (err) {
          log(`Delete failed — ${errorMessage(err)}`, "error");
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
            onFetchAll={handleFetchAll}
            fetchingAll={fetchingAll}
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
            onUpdateConfig={handleUpdateStreamConfig}
            onPush={handlePush}
            onCancel={handleCancel}
            onPushAll={handlePushAll}
            onCancelCampaign={handleCancelCampaign}
            onDelete={setDeleteTarget}
          />
        </div>
      </main>

      <ConfirmModal
        open={deleteTarget != null}
        title="Delete campaign"
        confirmLabel="Confirm delete"
        busy={
          deleteTarget != null &&
          isPending(`deleteCampaign:${deleteTarget.id}`)
        }
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) {
            void handleDeleteCampaign(deleteTarget);
          }
        }}
      >
        {deleteTarget && (
          <div className="space-y-2">
            <p className="text-gray-200">
              Точно удалить кампанию «{deleteTarget.name}»?
            </p>
            <p>
              {deleteTarget.keitaro_id == null
                ? "Это черновик (DRAFT), ещё не отправленный в Keitaro — он будет удалён сразу."
                : "Кампания будет помечена как PENDING DELETE локально и будет удалена из Keitaro только после «Push All to KT»."}
            </p>
          </div>
        )}
      </ConfirmModal>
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