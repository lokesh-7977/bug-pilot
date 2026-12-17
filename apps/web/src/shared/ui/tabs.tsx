import type { ReactNode } from "react";
import { cn } from "~/shared/lib/cn";

/** Tabs are links: each one has its own address, so a view can be shared and Back works. */
export const TabBar = ({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) => (
  <nav
    aria-label={label}
    className="flex gap-5 overflow-x-auto border-b border-line"
  >
    {children}
  </nav>
);

export const tabStyle = (active: boolean) =>
  cn(
    "flex shrink-0 items-center gap-1.5 border-b-2 px-0.5 pb-2.5 pt-1 font-medium transition-colors",
    active
      ? "border-ink text-ink"
      : "border-transparent text-ink-3 hover:text-ink",
  );

export const TabCount = ({ children }: { children: ReactNode }) => (
  <span className="font-mono text-xs text-ink-3">{children}</span>
);

/** The second level, for the views inside one tab. */
export const SubTabBar = ({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) => (
  <nav aria-label={label} className="flex gap-1 overflow-x-auto">
    {children}
  </nav>
);

export const subTabStyle = (active: boolean) =>
  cn(
    "shrink-0 rounded-md px-2.5 py-1 transition-colors",
    active ? "bg-tint font-medium text-ink" : "text-ink-3 hover:text-ink",
  );
