import type {
  Campaign,
  OfferRef,
  Stream,
  StreamOffer,
  UpdateStreamConfigPayload,
} from "../api";
import { Button } from "./Button";
import { StreamCard } from "./StreamCard";

interface StreamEditorProps {
  campaign: Campaign | null;
  offers: OfferRef[];
  offersLoading: boolean;
  isPending: (key: string) => boolean;
  onAddOffer: (stream: Stream, offer: OfferRef) => Promise<boolean>;
  onShareChange: (stream: Stream, offer: StreamOffer, share: number) => void;
  onTogglePin: (stream: Stream, offer: StreamOffer) => void;
  onRemove: (stream: Stream, offer: StreamOffer) => void;
  onBringBack: (stream: Stream, offer: StreamOffer) => void;
  onUpdateConfig: (stream: Stream, body: UpdateStreamConfigPayload) => void;
  onPush: (stream: Stream) => void;
  onCancel: (stream: Stream) => void;
  onPushAll: (campaign: Campaign) => void;
  onCancelCampaign: (campaign: Campaign) => void;
  onDelete: (campaign: Campaign) => void;
}

export function StreamEditor({
  campaign,
  offers,
  offersLoading,
  isPending,
  onAddOffer,
  onShareChange,
  onTogglePin,
  onRemove,
  onBringBack,
  onUpdateConfig,
  onPush,
  onCancel,
  onPushAll,
  onCancelCampaign,
  onDelete,
}: StreamEditorProps) {
  const streams = campaign?.streams ?? [];
  const isDraft = campaign != null && campaign.keitaro_id == null;
  // Campaign-level discard is available for a pending-delete campaign, a dirty
  // draft, or any dirty stream (backend restores a pending-delete campaign).
  const canDiscardCampaign =
    campaign != null &&
    (campaign.is_deleted ||
      campaign.keitaro_id == null ||
      streams.some((s) => s.is_dirty));
  const discardingCampaign =
    campaign != null && isPending(`cancelCampaign:${campaign.id}`);
  // Push All is available for a pending-delete campaign, a draft, or any dirty
  // stream — i.e. whenever there is something to flush to Keitaro.
  const canPushAll =
    campaign != null &&
    (campaign.is_deleted ||
      campaign.keitaro_id == null ||
      streams.some((s) => s.is_dirty));
  const pushingAll =
    campaign != null && isPending(`pushAll:${campaign.id}`);
  const deleting =
    campaign != null && isPending(`deleteCampaign:${campaign.id}`);

  return (
    <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-panel-border bg-panel p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-400">
          <span className="text-emerald">
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
            </svg>
          </span>
          <span>Streams Editor</span>
        </div>
        {campaign && (
          <div className="flex items-center gap-2">
            {campaign.is_deleted && (
              <span className="rounded-full border border-red-500/40 bg-red-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-red-400">
                Pending Delete
              </span>
            )}
            {isDraft && !campaign.is_deleted && (
              <span className="rounded-full border border-dirty/40 bg-dirty/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-dirty">
                Draft
              </span>
            )}
            <span className="max-w-[16rem] truncate font-mono text-xs text-gray-500">
              {campaign.name}
            </span>
            <Button
              variant="primary"
              onClick={() => onPushAll(campaign)}
              disabled={!canPushAll || pushingAll || discardingCampaign}
            >
              {pushingAll ? "Pushing…" : "Push All to KT"}
            </Button>
            <Button
              variant="danger"
              onClick={() => onDelete(campaign)}
              disabled={deleting}
            >
              Delete
            </Button>
            <Button
              variant="secondary"
              onClick={() => onCancelCampaign(campaign)}
              disabled={!canDiscardCampaign || discardingCampaign}
            >
              {discardingCampaign ? "Discarding…" : "Discard Changes"}
            </Button>
          </div>
        )}
      </div>

      <div className="mt-3 min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        {!campaign ? (
          <EmptyState message="Select a campaign to view its streams." />
        ) : streams.length === 0 ? (
          <EmptyState message="No streams loaded. Use “Fetch Streams from KT”." />
        ) : (
          streams.map((stream) => (
            <StreamCard
              key={stream.id}
              stream={stream}
              campaignGeo={campaign?.geo ?? []}
              offers={offers}
              offersLoading={offersLoading}
              isPending={isPending}
              onAddOffer={(offer) => onAddOffer(stream, offer)}
              onShareChange={(offer, share) => onShareChange(stream, offer, share)}
              onTogglePin={(offer) => onTogglePin(stream, offer)}
              onRemove={(offer) => onRemove(stream, offer)}
              onBringBack={(offer) => onBringBack(stream, offer)}
              onUpdateConfig={(body) => onUpdateConfig(stream, body)}
              onPush={() => onPush(stream)}
              onCancel={() => onCancel(stream)}
            />
          ))
        )}
      </div>
    </div>
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <div className="flex h-full min-h-[200px] items-center justify-center rounded-lg border border-dashed border-input-border bg-input/30 text-sm text-gray-600">
      {message}
    </div>
  );
}