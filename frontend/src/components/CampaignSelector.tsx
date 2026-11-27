import type { Campaign } from "../api";
import { Button } from "./Button";
import { SectionHeader } from "./SectionHeader";

interface CampaignSelectorProps {
  campaigns: Campaign[];
  loading: boolean;
  selectedId: number | null;
  onSelect: (id: number) => void;
  onFetch: () => void;
  fetching: boolean;
}

export function CampaignSelector({
  campaigns,
  loading,
  selectedId,
  onSelect,
  onFetch,
  fetching,
}: CampaignSelectorProps) {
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
                {c.name} (KT #{c.keitaro_id})
              </option>
            ))
          )}
        </select>

        <Button
          variant="secondary"
          onClick={onFetch}
          // The fetch-streams backend route is not implemented yet; keep the
          // handler wired for Cycle 2 but disable the button to avoid a
          // guaranteed error log.
          disabled
          title="Available in Cycle 2"
          className="w-full"
        >
          {fetching ? "Fetching…" : "Fetch Streams from KT"}
        </Button>
      </div>
    </section>
  );
}