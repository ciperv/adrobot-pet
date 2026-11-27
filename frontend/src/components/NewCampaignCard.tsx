import { useState } from "react";
import type {
  CreateCampaignPayload,
  DomainRef,
  GroupRef,
  OfferRef,
  TrafficSourceRef,
} from "../api";
import { Button } from "./Button";
import { OfferAutocomplete } from "./OfferAutocomplete";
import { SectionHeader } from "./SectionHeader";

interface NewCampaignCardProps {
  offers: OfferRef[];
  offersLoading: boolean;
  domains: DomainRef[];
  groups: GroupRef[];
  trafficSources: TrafficSourceRef[];
  creating: boolean;
  onCreate: (payload: CreateCampaignPayload) => void;
}

export function NewCampaignCard({
  offers,
  offersLoading,
  domains,
  groups,
  trafficSources,
  creating,
  onCreate,
}: NewCampaignCardProps) {
  const [name, setName] = useState("");
  const [geo, setGeo] = useState("");
  const [redirectUrl, setRedirectUrl] = useState("https://google.com");
  const [offer, setOffer] = useState<OfferRef | null>(null);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [domainId, setDomainId] = useState("");
  const [groupId, setGroupId] = useState("");
  const [trafficSourceId, setTrafficSourceId] = useState("");

  const canSubmit = name.trim() !== "" && geo.trim() !== "" && offer !== null;

  function submit() {
    if (!canSubmit || !offer) {
      return;
    }
    const payload: CreateCampaignPayload = {
      name: name.trim(),
      geo: geo.trim(),
      offer_id: offer.id,
      redirect_url: redirectUrl.trim() === "" ? "https://google.com" : redirectUrl.trim(),
    };
    if (domainId) {
      payload.domain_id = Number(domainId);
    }
    if (groupId) {
      payload.group_id = Number(groupId);
    }
    if (trafficSourceId) {
      payload.traffic_source_id = Number(trafficSourceId);
    }
    onCreate(payload);
  }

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
            <path d="M12 5v14M5 12h14" />
          </svg>
        }
      >
        New Campaign
      </SectionHeader>

      <div className="mt-3 space-y-3">
        <div>
          <label className="mb-1 block text-xs font-medium text-gray-400">
            Name
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Campaign name"
            className="w-full rounded-lg border border-input-border bg-input px-3 py-2 text-sm text-gray-100 placeholder:text-gray-500 focus:border-emerald/60 focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-400">
            Geo
          </label>
          <input
            type="text"
            value={geo}
            onChange={(e) => setGeo(e.target.value)}
            placeholder="MX,AU,RO"
            className="w-full rounded-lg border border-input-border bg-input px-3 py-2 font-mono text-sm text-gray-100 placeholder:text-gray-500 focus:border-emerald/60 focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-400">
            Redirect URL
          </label>
          <input
            type="text"
            value={redirectUrl}
            onChange={(e) => setRedirectUrl(e.target.value)}
            placeholder="https://google.com"
            className="w-full rounded-lg border border-input-border bg-input px-3 py-2 font-mono text-sm text-gray-100 placeholder:text-gray-500 focus:border-emerald/60 focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-gray-400">
            Offer
          </label>
          <OfferAutocomplete
            offers={offers}
            loading={offersLoading}
            selectedId={offer?.id ?? null}
            onSelect={setOffer}
          />
        </div>

        <button
          type="button"
          onClick={() => setAdvancedOpen((v) => !v)}
          className="flex items-center gap-1 text-xs font-medium text-gray-400 hover:text-gray-200"
        >
          <svg
            width="12"
            height="12"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            className={advancedOpen ? "rotate-90 transition-transform" : "transition-transform"}
          >
            <path d="M9 18l6-6-6-6" />
          </svg>
          Advanced
        </button>

        {advancedOpen && (
          <div className="space-y-3 rounded-lg border border-input-border bg-input/50 p-3">
            <SelectField
              label="Domain"
              value={domainId}
              onChange={setDomainId}
              placeholder="Auto (in.posdk.xyz)"
              options={domains.map((d) => ({ id: d.id, name: d.name }))}
            />
            <SelectField
              label="Group"
              value={groupId}
              onChange={setGroupId}
              placeholder="Auto (FORTESTS)"
              options={groups.map((g) => ({ id: g.id, name: g.name }))}
            />
            <SelectField
              label="Traffic Source"
              value={trafficSourceId}
              onChange={setTrafficSourceId}
              placeholder="Auto (FORTESTS)"
              options={trafficSources.map((t) => ({ id: t.id, name: t.name }))}
            />
          </div>
        )}

        <Button
          variant="primary"
          onClick={submit}
          disabled={!canSubmit || creating}
          className="w-full"
        >
          {creating ? "Creating…" : "Create Campaign"}
        </Button>
      </div>
    </section>
  );
}

interface SelectFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  options: { id: number; name: string }[];
}

function SelectField({
  label,
  value,
  onChange,
  placeholder,
  options,
}: SelectFieldProps) {
  return (
    <div>
      <label className="mb-1 block text-xs font-medium text-gray-400">
        {label}
      </label>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-input-border bg-input px-3 py-2 text-sm text-gray-100 focus:border-emerald/60 focus:outline-none"
      >
        <option value="">{placeholder}</option>
        {options.map((o) => (
          <option key={o.id} value={o.id}>
            {o.name} (#{o.id})
          </option>
        ))}
      </select>
    </div>
  );
}