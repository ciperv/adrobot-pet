import type { Campaign, OfferRef, StreamOffer } from "../api";
import { Button } from "./Button";
import { StreamCard } from "./StreamCard";

interface StreamEditorProps {
  campaign: Campaign | null;
  offers: OfferRef[];
  offersLoading: boolean;
  isPending: (key: string) => boolean;
  onAddOffer: (streamId: number, offer: OfferRef) => Promise<boolean>;
  onShareChange: (offer: StreamOffer, share: number) => void;
  onTogglePin: (offer: StreamOffer) => void;
  onRemove: (offer: StreamOffer) => void;
  onBringBack: (offer: StreamOffer) => void;
  onPush: (streamId: number) => void;
  onCancel: (streamId: number) => void;
  onCancelCampaign: (campaign: Campaign) => void;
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
  onPush,
  onCancel,
  onCancelCampaign,
}: StreamEditorProps) {
  const streams = campaign?.streams ?? [];
  const isDraft = campaign != null && campaign.keitaro_id == null;
  // Campaign-level discard is available for a dirty draft or any dirty stream.
  const canDiscardCampaign =
    campaign != null &&
    (campaign.keitaro_id == null || streams.some((s) => s.is_dirty));
  const discardingCampaign =
    campaign != null && isPending(`cancelCampaign:${campaign.id}`);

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
            {isDraft && (
              <span className="rounded-full border border-dirty/40 bg-dirty/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-dirty">
                Draft
              </span>
            )}
            <span className="max-w-[16rem] truncate font-mono text-xs text-gray-500">
              {campaign.name}
            </span>
            <Button
              variant="danger"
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
              offers={offers}
              offersLoading={offersLoading}
              isPending={isPending}
              onAddOffer={(offer) => onAddOffer(stream.id, offer)}
              onShareChange={onShareChange}
              onTogglePin={onTogglePin}
              onRemove={onRemove}
              onBringBack={onBringBack}
              onPush={() => onPush(stream.id)}
              onCancel={() => onCancel(stream.id)}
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