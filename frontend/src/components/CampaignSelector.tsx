import type { Campaign } from "../api";
import { Button } from "./Button";
import { SectionHeader } from "./SectionHeader";

interface CampaignSelectorProps {
  campaigns: Campaign[];
  loading: boolean;
  selectedId: number | null;
  isDraft: boolean;
  onSelect: (id: number) => void;
  onFetch: () => void;
  fetching: boolean;
  onFetchAll: () => void;
  fetchingAll: boolean;
}

export function CampaignSelector({
  campaigns,
  loading,
  selectedId,
  isDraft,
  onSelect,
  onFetch,
  fetching,
  onFetchAll,
  fetchingAll,
}: CampaignSelectorProps) {
  const selected = campaigns.find((c) => c.id === selectedId) ?? null;
  return (
    <section className="rounded-xl border border-panel-border bg-panel p-4">
      <SectionHeader
        icon={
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
            <path d="M3 7h18M3 12h18M3 17h18" />
          </svg>
        }
      >
        Campaigns
      </SectionHeader>

      <div className="mt-3 space-y-2">
        <div className="flex items-center gap-2">
          <select
            value={selectedId ?? ""}
            onChange={(e) => onSelect(Number(e.target.value))}
            disabled={loading || campaigns.length === 0}
            className="w-full rounded-lg border border-input-border bg-input px-3 py-2 text-sm text-gray-100 focus:border-emerald/60 focus:outline-none disabled:opacity-50"
          >
            {campaigns.length === 0 ? (
              <option value="">
                {loading ? "Loading campaigns…" : "No campaigns yet"}
              </option>
            ) : (
              campaigns.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} (KT #{c.keitaro_id ?? "DRAFT"})
                  {c.is_deleted ? " — PENDING DELETE" : ""}
                </option>
              ))
            )}
          </select>
          {selected?.is_deleted && (
            <span className="shrink-0 rounded-full border border-red-500/40 bg-red-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-red-400">
              Pending Delete
            </span>
          )}
        </div>

        <div className="flex gap-2">
          <Button
            variant="secondary"
            onClick={onFetch}
            disabled={fetching || selectedId == null || isDraft}
            title={isDraft ? "Push the campaign to KT first" : undefined}
            className="flex-1"
          >
            {fetching ? "Fetching…" : "Fetch Streams from KT"}
          </Button>
          <Button
            variant="secondary"
            onClick={onFetchAll}
            disabled={fetchingAll || loading}
            className="flex-1"
          >
            {fetchingAll ? "Fetching all…" : "Fetch All"}
          </Button>
        </div>
      </div>
    </section>
  );
}