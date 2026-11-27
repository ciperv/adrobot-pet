export type ConnectionStatus = "checking" | "connected" | "disconnected";

interface TopBarProps {
  status: ConnectionStatus;
}

const GITHUB_URL = "https://github.com/ciperv/adrobot-pet";

function StatusBadge({ status }: { status: ConnectionStatus }) {
  if (status === "connected") {
    return (
      <div className="flex items-center gap-2 rounded-full border border-emerald/30 bg-emerald/[0.12] px-3 py-1 text-xs font-mono text-emerald-light">
        <span className="h-2 w-2 rounded-full bg-emerald" />
        Connected
      </div>
    );
  }
  if (status === "checking") {
    return (
      <div className="flex items-center gap-2 rounded-full border border-input-border bg-input px-3 py-1 text-xs font-mono text-gray-400">
        <span className="h-2 w-2 animate-pulse rounded-full bg-gray-500" />
        Checking…
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 rounded-full border border-red-500/30 bg-red-500/10 px-3 py-1 text-xs font-mono text-red-400">
      <span className="h-2 w-2 rounded-full bg-red-500" />
      Disconnected
    </div>
  );
}

export function TopBar({ status }: TopBarProps) {
  return (
    <header className="flex items-center justify-between border-b border-panel-border bg-panel px-6 py-3">
      <div className="flex items-center gap-2">
        <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald/[0.12] text-emerald">
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M3 3v18h18" />
            <path d="M7 14l4-4 3 3 5-6" />
          </svg>
        </div>
        <h1 className="text-sm font-semibold tracking-tight text-gray-100">
          KeitaroWrapper
        </h1>
      </div>

      <StatusBadge status={status} />

      <a
        href={GITHUB_URL}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1.5 rounded-lg border border-input-border bg-input px-3 py-1.5 text-xs font-medium text-gray-300 transition-colors hover:border-emerald/50 hover:text-gray-100"
      >
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="currentColor"
          aria-hidden="true"
        >
          <path d="M12 .5C5.73.5.5 5.73.5 12a11.5 11.5 0 0 0 7.86 10.92c.58.1.79-.25.79-.56v-2.17c-3.2.7-3.88-1.36-3.88-1.36-.53-1.34-1.29-1.7-1.29-1.7-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.23-1.28-5.23-5.7 0-1.26.45-2.29 1.19-3.1-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11 11 0 0 1 5.8 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.84 1.19 3.1 0 4.43-2.69 5.4-5.25 5.69.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 23.5 12C23.5 5.73 18.27.5 12 .5Z" />
        </svg>
        GitHub
      </a>
    </header>
  );
}