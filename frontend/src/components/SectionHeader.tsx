import type { ReactNode } from "react";

interface SectionHeaderProps {
  icon: ReactNode;
  children: ReactNode;
  right?: ReactNode;
}

// Section headers are UPPERCASE, text-xs font-semibold tracking-wider
// text-gray-400 with a leading icon (AGENTS.md section 3).
export function SectionHeader({ icon, children, right }: SectionHeaderProps) {
  return (
    <div className="flex items-center justify-between">
      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-400">
        <span className="text-emerald">{icon}</span>
        <span>{children}</span>
      </div>
      {right}
    </div>
  );
}