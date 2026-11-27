import { useEffect, useRef } from "react";
import { useActivityLog, type LogLevel } from "../store/ActivityLogContext";
import { SectionHeader } from "./SectionHeader";

const levelColor: Record<LogLevel, string> = {
  info: "text-gray-300",
  success: "text-emerald-light",
  error: "text-red-400",
  muted: "text-gray-500",
};

export function ActivityConsole() {
  const { entries, clear } = useActivityLog();
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [entries]);

  return (
    <section className="flex min-h-0 flex-1 flex-col rounded-xl border border-panel-border bg-panel p-4">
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
            <path d="M4 17l6-6-6-6M12 19h8" />
          </svg>
        }
        right={
          <button
            type="button"
            onClick={clear}
            className="text-xs font-medium text-gray-500 hover:text-gray-300"
          >
            Clear
          </button>
        }
      >
        Activity Console
      </SectionHeader>

      <div
        ref={scrollRef}
        className="mt-3 min-h-0 flex-1 overflow-y-auto rounded-lg border border-input-border bg-input p-2 font-mono text-xs leading-relaxed"
      >
        {entries.length === 0 ? (
          <div className="text-gray-600">Awaiting activity…</div>
        ) : (
          entries.map((entry) => (
            <div key={entry.id} className="flex gap-2">
              <span className="shrink-0 text-gray-600">[{entry.time}]</span>
              <span className={levelColor[entry.level]}>{entry.message}</span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}