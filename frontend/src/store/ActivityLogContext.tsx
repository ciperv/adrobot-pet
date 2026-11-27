import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

export type LogLevel = "info" | "success" | "error" | "muted";

export interface LogEntry {
  id: number;
  time: string;
  level: LogLevel;
  message: string;
}

interface ActivityLogContextValue {
  entries: LogEntry[];
  log: (message: string, level?: LogLevel) => void;
  clear: () => void;
}

const ActivityLogContext = createContext<ActivityLogContextValue | null>(null);

function timestamp(): string {
  const now = new Date();
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}

export function ActivityLogProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState<LogEntry[]>([]);
  const nextId = useRef(1);

  const log = useCallback((message: string, level: LogLevel = "info") => {
    const entry: LogEntry = {
      id: nextId.current++,
      time: timestamp(),
      level,
      message,
    };
    setEntries((prev) => [...prev, entry]);
  }, []);

  const clear = useCallback(() => setEntries([]), []);

  const value = useMemo<ActivityLogContextValue>(
    () => ({ entries, log, clear }),
    [entries, log, clear],
  );

  return (
    <ActivityLogContext.Provider value={value}>
      {children}
    </ActivityLogContext.Provider>
  );
}

export function useActivityLog(): ActivityLogContextValue {
  const ctx = useContext(ActivityLogContext);
  if (!ctx) {
    throw new Error("useActivityLog must be used within an ActivityLogProvider");
  }
  return ctx;
}