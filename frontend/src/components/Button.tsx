import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  children: ReactNode;
}

const base =
  "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40";

const variants: Record<Variant, string> = {
  primary:
    "bg-emerald text-black hover:bg-emerald-light disabled:hover:bg-emerald",
  secondary:
    "bg-input text-gray-200 border border-input-border hover:border-emerald/50",
  ghost: "text-gray-400 hover:text-gray-200",
  danger:
    "bg-transparent text-red-400 border border-red-500/30 hover:bg-red-500/10",
};

export function Button({
  variant = "secondary",
  children,
  className,
  ...rest
}: ButtonProps) {
  return (
    <button className={`${base} ${variants[variant]} ${className ?? ""}`} {...rest}>
      {children}
    </button>
  );
}