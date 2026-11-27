import { useEffect, useState } from "react";
import type { StreamOffer } from "../api";

interface OffersTableProps {
  offers: StreamOffer[];
  isPending: (key: string) => boolean;
  onShareChange: (offer: StreamOffer, share: number) => void;
  onTogglePin: (offer: StreamOffer) => void;
  onRemove: (offer: StreamOffer) => void;
}

export function OffersTable({
  offers,
  isPending,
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
                  <ShareInput
                    offer={offer}
                    busy={isPending(`share:${offer.id}`)}
                    onCommit={onShareChange}
                  />
                </td>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    onClick={() => onTogglePin(offer)}
                    disabled={isPending(`pin:${offer.id}`)}
                    className={
                      offer.is_pinned
                        ? "rounded-md border border-emerald/40 bg-emerald/[0.12] px-2 py-1 text-xs font-medium text-emerald-light disabled:cursor-not-allowed disabled:opacity-40"
                        : "rounded-md border border-input-border bg-input px-2 py-1 text-xs font-medium text-gray-400 hover:text-gray-200 disabled:cursor-not-allowed disabled:opacity-40"
                    }
                  >
                    {isPending(`pin:${offer.id}`)
                      ? "…"
                      : offer.is_pinned
                        ? "Pinned"
                        : "Pin"}
                  </button>
                </td>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    onClick={() => onRemove(offer)}
                    disabled={isPending(`remove:${offer.id}`)}
                    className="rounded-md border border-red-500/30 px-2 py-1 text-xs font-medium text-red-400 hover:bg-red-500/10 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    {isPending(`remove:${offer.id}`) ? "…" : "Remove"}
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

interface ShareInputProps {
  offer: StreamOffer;
  busy: boolean;
  onCommit: (offer: StreamOffer, share: number) => void;
}

// Local draft state so typing does not fire a PATCH per keystroke. The value is
// committed on blur or Enter, and re-synced whenever the server truth changes
// (the backend recalculates shares and may auto-pin on a manual share, so the
// server value always wins once the request resolves).
function ShareInput({ offer, busy, onCommit }: ShareInputProps) {
  const [draft, setDraft] = useState(String(offer.current_share));

  useEffect(() => {
    setDraft(String(offer.current_share));
  }, [offer.current_share]);

  function commit() {
    if (busy) {
      return;
    }
    const parsed = Number(draft);
    if (!Number.isFinite(parsed)) {
      setDraft(String(offer.current_share));
      return;
    }
    const clamped = Math.max(0, Math.min(100, Math.round(parsed)));
    setDraft(String(clamped));
    if (clamped !== offer.current_share) {
      onCommit(offer, clamped);
    }
  }

  return (
    <input
      type="number"
      min={0}
      max={100}
      value={draft}
      disabled={busy}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.currentTarget.blur();
        }
      }}
      className="w-20 rounded-md border border-input-border bg-input px-2 py-1 text-right font-mono text-sm text-gray-100 focus:border-emerald/60 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
    />
  );
}