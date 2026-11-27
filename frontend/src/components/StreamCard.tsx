import { useState } from "react";
import type { OfferRef, Stream, StreamOffer } from "../api";
import { Button } from "./Button";
import { OfferAutocomplete } from "./OfferAutocomplete";
import { OffersTable } from "./OffersTable";
import { RemovedOffers } from "./RemovedOffers";

interface StreamCardProps {
  stream: Stream;
  offers: OfferRef[];
  offersLoading: boolean;
  isPending: (key: string) => boolean;
  onAddOffer: (offer: OfferRef) => Promise<boolean>;
  onShareChange: (offer: StreamOffer, share: number) => void;
  onTogglePin: (offer: StreamOffer) => void;
  onRemove: (offer: StreamOffer) => void;
  onBringBack: (offer: StreamOffer) => void;
  onPush: () => void;
  onCancel: () => void;
}

export function StreamCard({
  stream,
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
}: StreamCardProps) {
  const streamOffers = stream.offers ?? [];
  const dirty = stream.is_dirty;
  const [pickedOffer, setPickedOffer] = useState<OfferRef | null>(null);

  const pushing = isPending(`push:${stream.id}`);
  const cancelling = isPending(`cancel:${stream.id}`);
  const adding = isPending(`add:${stream.id}`);

  async function addPicked() {
    if (!pickedOffer || adding) {
      return;
    }
    const picked = pickedOffer;
    const ok = await onAddOffer(picked);
    // Clear the picker + search box only after a successful add. If the add
    // failed, keep the selection so the user can retry.
    if (ok) {
      setPickedOffer(null);
    }
  }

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
            <span>KT #{stream.keitaro_id ?? "—"}</span>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Button
            variant="primary"
            onClick={onPush}
            disabled={!dirty || pushing || cancelling}
          >
            {pushing ? "Pushing…" : "Push to KT"}
          </Button>
          <Button
            variant="secondary"
            onClick={onCancel}
            disabled={!dirty || cancelling || pushing}
          >
            {cancelling ? "Cancelling…" : "Cancel"}
          </Button>
        </div>
      </div>

      <div className="mt-3">
        <OffersTable
          offers={streamOffers}
          isPending={isPending}
          onShareChange={onShareChange}
          onTogglePin={onTogglePin}
          onRemove={onRemove}
        />

        <div className="mt-3 flex items-end gap-2">
          <div className="min-w-0 flex-1">
            <label className="mb-1 block text-xs font-medium text-gray-400">
              Add Offer
            </label>
            <OfferAutocomplete
              offers={offers}
              loading={offersLoading}
              selectedId={pickedOffer?.id ?? null}
              onSelect={setPickedOffer}
            />
          </div>
          <Button
            variant="secondary"
            onClick={addPicked}
            disabled={!pickedOffer || adding}
          >
            {adding ? "Adding…" : "Add"}
          </Button>
        </div>

        <RemovedOffers
          offers={streamOffers}
          isPending={isPending}
          onBringBack={onBringBack}
        />
      </div>
    </div>
  );
}