import type { Stream, StreamOffer } from "../api";
import { Button } from "./Button";
import { OffersTable } from "./OffersTable";
import { RemovedOffers } from "./RemovedOffers";

interface StreamCardProps {
  stream: Stream;
  onShareChange: (offer: StreamOffer, share: number) => void;
  onTogglePin: (offer: StreamOffer) => void;
  onRemove: (offer: StreamOffer) => void;
  onBringBack: (offer: StreamOffer) => void;
  onPush: () => void;
  onCancel: () => void;
}

export function StreamCard({
  stream,
  onShareChange,
  onTogglePin,
  onRemove,
  onBringBack,
  onPush,
  onCancel,
}: StreamCardProps) {
  const offers = stream.offers ?? [];
  const dirty = stream.is_dirty;

  return (
    <div
      className={
        dirty
          ? "rounded-xl border border-dirty/40 bg-panel p-4"
          : "rounded-xl border border-panel-border bg-panel p-4"
      }
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h3 className="truncate text-sm font-semibold text-gray-100">
              {stream.name}
            </h3>
            {dirty && (
              <span className="rounded-full border border-dirty/40 bg-dirty/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-dirty">
                Unsynced Changes
              </span>
            )}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-3 font-mono text-xs text-gray-500">
            <span>POS {stream.position}</span>
            <span>SCHEMA {stream.schema}</span>
            <span>KT #{stream.keitaro_id}</span>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Button
            variant="primary"
            onClick={onPush}
            disabled={!dirty}
          >
            Push to KT
          </Button>
          <Button
            variant="secondary"
            onClick={onCancel}
            disabled={!dirty}
          >
            Cancel
          </Button>
        </div>
      </div>

      <div className="mt-3">
        <OffersTable
          offers={offers}
          disabled={!dirty}
          onShareChange={onShareChange}
          onTogglePin={onTogglePin}
          onRemove={onRemove}
        />
        <RemovedOffers
          offers={offers}
          disabled={!dirty}
          onBringBack={onBringBack}
        />
      </div>
    </div>
  );
}