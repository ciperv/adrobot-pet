import type { StreamOffer } from "../api";

interface RemovedOffersProps {
  offers: StreamOffer[];
  isPending: (key: string) => boolean;
  onBringBack: (offer: StreamOffer) => void;
}

export function RemovedOffers({ offers, isPending, onBringBack }: RemovedOffersProps) {
  const removed = offers.filter((o) => o.status === "removed");

  return (
    <div className="mt-3">
      <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
        Removed Offers
      </div>
      {removed.length === 0 ? (
        <div className="rounded-lg border border-input-border bg-removed px-3 py-2 text-xs text-removed-text">
          No removed offers
        </div>
      ) : (
        <ul className="space-y-1">
          {removed.map((offer) => {
            const bringing = isPending(`bringback:${offer.id}`);
            return (
              <li
                key={offer.id}
                className="flex items-center justify-between rounded-lg border border-input-border bg-removed px-3 py-2"
              >
                <div className="flex items-center gap-2">
                  <span className="truncate text-sm text-removed-text">
                    {offer.offer_name}
                  </span>
                  <span className="font-mono text-xs text-removed-text/70">
                    #{offer.offer_id}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => onBringBack(offer)}
                  disabled={bringing}
                  className="rounded-md border border-emerald/30 bg-emerald/[0.12] px-2 py-1 text-xs font-medium text-emerald-light hover:bg-emerald/20 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {bringing ? "…" : "Bring Back"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}