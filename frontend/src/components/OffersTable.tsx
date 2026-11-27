import type { StreamOffer } from "../api";

interface OffersTableProps {
  offers: StreamOffer[];
  disabled: boolean;
  onShareChange: (offer: StreamOffer, share: number) => void;
  onTogglePin: (offer: StreamOffer) => void;
  onRemove: (offer: StreamOffer) => void;
}

export function OffersTable({
  offers,
  disabled,
  onShareChange,
  onTogglePin,
  onRemove,
}: OffersTableProps) {
  const active = offers.filter((o) => o.status === "active");

  return (
    <div className="overflow-hidden rounded-lg border border-input-border">
      <table className="w-full text-left text-sm">
        <thead className="bg-input text-xs uppercase tracking-wider text-gray-500">
          <tr>
            <th className="px-3 py-2 font-semibold">Offer</th>
            <th className="w-28 px-3 py-2 font-semibold">Share %</th>
            <th className="w-20 px-3 py-2 font-semibold">Pin</th>
            <th className="w-24 px-3 py-2 font-semibold">Remove</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-input-border">
          {active.length === 0 ? (
            <tr>
              <td
                colSpan={4}
                className="px-3 py-3 text-center text-xs text-gray-600"
              >
                No active offers
              </td>
            </tr>
          ) : (
            active.map((offer) => (
              <tr key={offer.id} className="bg-input/40">
                <td className="px-3 py-2">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-gray-100">
                      {offer.offer_name}
                    </span>
                    <span className="font-mono text-xs text-gray-600">
                      #{offer.offer_id}
                    </span>
                  </div>
                </td>
                <td className="px-3 py-2">
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={offer.current_share}
                    disabled={disabled}
                    onChange={(e) =>
                      onShareChange(offer, Number(e.target.value))
                    }
                    className="w-20 rounded-md border border-input-border bg-input px-2 py-1 text-right font-mono text-sm text-gray-100 focus:border-emerald/60 focus:outline-none disabled:opacity-50"
                  />
                </td>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onTogglePin(offer)}
                    className={
                      offer.is_pinned
                        ? "rounded-md border border-emerald/40 bg-emerald/[0.12] px-2 py-1 text-xs font-medium text-emerald-light disabled:opacity-50"
                        : "rounded-md border border-input-border bg-input px-2 py-1 text-xs font-medium text-gray-400 hover:text-gray-200 disabled:opacity-50"
                    }
                  >
                    {offer.is_pinned ? "Pinned" : "Pin"}
                  </button>
                </td>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onRemove(offer)}
                    className="rounded-md border border-red-500/30 px-2 py-1 text-xs font-medium text-red-400 hover:bg-red-500/10 disabled:opacity-50"
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}