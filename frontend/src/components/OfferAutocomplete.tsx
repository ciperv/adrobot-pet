import { useEffect, useMemo, useRef, useState } from "react";
import type { OfferRef } from "../api";

interface OfferAutocompleteProps {
  offers: OfferRef[];
  loading: boolean;
  selectedId: number | null;
  onSelect: (offer: OfferRef | null) => void;
}

export function OfferAutocomplete({
  offers,
  loading,
  selectedId,
  onSelect,
}: OfferAutocompleteProps) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  // Defensive normalization: the API is expected to return a plain array, but a
  // proxy error / empty / unexpected payload (e.g. an object) must never crash
  // the component with `offers.find is not a function`.
  const safeOffers = useMemo<OfferRef[]>(
    () =>
      Array.isArray(offers)
        ? offers
        : Array.isArray((offers as { items?: unknown })?.items)
          ? ((offers as { items: OfferRef[] }).items)
          : [],
    [offers],
  );

  const selected = useMemo(
    () => safeOffers.find((o) => o.id === selectedId) ?? null,
    [safeOffers, selectedId],
  );

  useEffect(() => {
    // Sync the search box with the selection: show the selected offer's name,
    // or clear it when nothing is selected (e.g. right after a successful Add).
    setQuery(selected ? selected.name : "");
  }, [selected]);

  useEffect(() => {
    function onClickOutside(e: MouseEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || selected?.name === query) {
      return safeOffers.slice(0, 20);
    }
    return safeOffers
      .filter((o) => o.name.toLowerCase().includes(q))
      .slice(0, 20);
  }, [safeOffers, query, selected]);

  return (
    <div ref={containerRef} className="relative">
      <input
        type="text"
        value={query}
        placeholder={loading ? "Loading offers…" : "Search offer by name"}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
          if (selected) {
            onSelect(null);
          }
        }}
        className="w-full rounded-lg border border-input-border bg-input px-3 py-2 text-sm text-gray-100 placeholder:text-gray-500 focus:border-emerald/60 focus:outline-none"
      />
      {open && (
        <div className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-lg border border-input-border bg-input py-1 shadow-xl">
          {filtered.length === 0 ? (
            <div className="px-3 py-2 text-xs text-gray-500">
              {loading ? "Loading offers…" : "No offers found"}
            </div>
          ) : (
            filtered.map((offer) => (
              <button
                key={offer.id}
                type="button"
                onClick={() => {
                  onSelect(offer);
                  setQuery(offer.name);
                  setOpen(false);
                }}
                className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm text-gray-200 hover:bg-emerald/[0.12]"
              >
                <span className="truncate">{offer.name}</span>
                <span className="font-mono text-xs text-gray-500">
                  #{offer.id}
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}