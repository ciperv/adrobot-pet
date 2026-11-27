import { useEffect, useState } from "react";
import type {
  OfferRef,
  Stream,
  StreamOffer,
  UpdateStreamConfigPayload,
} from "../api";
import { Button } from "./Button";
import { OfferAutocomplete } from "./OfferAutocomplete";
import { OffersTable } from "./OffersTable";
import { RemovedOffers } from "./RemovedOffers";

const DEFAULT_REDIRECT_URL = "https://google.com";

interface StreamCardProps {
  stream: Stream;
  campaignGeo: string[];
  offers: OfferRef[];
  offersLoading: boolean;
  isPending: (key: string) => boolean;
  onAddOffer: (offer: OfferRef) => Promise<boolean>;
  onShareChange: (offer: StreamOffer, share: number) => void;
  onTogglePin: (offer: StreamOffer) => void;
  onRemove: (offer: StreamOffer) => void;
  onBringBack: (offer: StreamOffer) => void;
  onUpdateConfig: (body: UpdateStreamConfigPayload) => void;
  onPush: () => void;
  onCancel: () => void;
}

export function StreamCard({
  stream,
  campaignGeo,
  offers,
  offersLoading,
  isPending,
  onAddOffer,
  onShareChange,
  onTogglePin,
  onRemove,
  onBringBack,
  onUpdateConfig,
  onPush,
  onCancel,
}: StreamCardProps) {
  const streamOffers = stream.offers ?? [];
  const dirty = stream.is_dirty;
  const isRedirect = stream.schema === "redirect";
  const [pickedOffer, setPickedOffer] = useState<OfferRef | null>(null);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  // Local editable config for the redirect stream. Seeded from server truth and
  // re-synced whenever the server values change (e.g. after Push / Cancel).
  const campaignGeoStr = campaignGeo.join(",");
  const [redirectUrl, setRedirectUrl] = useState(
    stream.redirect_url ?? DEFAULT_REDIRECT_URL,
  );
  const [geoInput, setGeoInput] = useState(
    stream.geo_filters ?? campaignGeoStr,
  );

  useEffect(() => {
    setRedirectUrl(stream.redirect_url ?? DEFAULT_REDIRECT_URL);
    setGeoInput(stream.geo_filters ?? campaignGeoStr);
  }, [stream.redirect_url, stream.geo_filters, campaignGeoStr]);

  const pushing = isPending(`push:${stream.id}`);
  const cancelling = isPending(`cancel:${stream.id}`);
  const adding = isPending(`add:${stream.id}`);
  const configPending = isPending(`config:${stream.id}`);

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

  // Persist the redirect config only when a field actually changed, so a plain
  // focus/blur does not needlessly mark the stream dirty.
  function commitConfig() {
    if (configPending) {
      return;
    }
    const body: UpdateStreamConfigPayload = {};
    const nextRedirect =
      redirectUrl.trim() === "" ? DEFAULT_REDIRECT_URL : redirectUrl.trim();
    const currentRedirect = stream.redirect_url ?? DEFAULT_REDIRECT_URL;
    const nextGeo = geoInput.trim();
    const currentGeo = stream.geo_filters ?? campaignGeoStr;

    if (nextRedirect !== currentRedirect) {
      body.redirect_url = nextRedirect;
    }
    if (nextGeo !== currentGeo) {
      body.geo_filters = nextGeo;
    }
    if (Object.keys(body).length === 0) {
      return;
    }
    onUpdateConfig(body);
  }

  function onConfigKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.currentTarget.blur();
    }
  }

  const offersUi = (
    <>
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
    </>
  );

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

      {isRedirect ? (
        <div className="mt-3 space-y-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-400">
              Redirect URL
            </label>
            <input
              type="text"
              value={redirectUrl}
              onChange={(e) => setRedirectUrl(e.target.value)}
              onBlur={commitConfig}
              onKeyDown={onConfigKeyDown}
              disabled={configPending}
              placeholder={DEFAULT_REDIRECT_URL}
              className="w-full rounded-lg border border-input-border bg-input px-3 py-2 font-mono text-sm text-gray-100 placeholder:text-gray-500 focus:border-emerald/60 focus:outline-none disabled:opacity-60"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-gray-400">
              Geo (Countries)
            </label>
            <input
              type="text"
              value={geoInput}
              onChange={(e) => setGeoInput(e.target.value)}
              onBlur={commitConfig}
              onKeyDown={onConfigKeyDown}
              disabled={configPending}
              placeholder="MX,AU,RO"
              className="w-full rounded-lg border border-input-border bg-input px-3 py-2 font-mono text-sm text-gray-100 placeholder:text-gray-500 focus:border-emerald/60 focus:outline-none disabled:opacity-60"
            />
          </div>

          <div className="flex justify-end">
            <Button
              variant="secondary"
              onClick={commitConfig}
              disabled={configPending}
            >
              {configPending ? "Applying…" : "Apply"}
            </Button>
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
              className={
                advancedOpen
                  ? "rotate-90 transition-transform"
                  : "transition-transform"
              }
            >
              <path d="M9 18l6-6-6-6" />
            </svg>
            Advanced
          </button>

          {advancedOpen && (
            <div className="rounded-lg border border-input-border bg-input/30 p-3">
              {offersUi}
            </div>
          )}
        </div>
      ) : (
        <div className="mt-3">{offersUi}</div>
      )}
    </div>
  );
}