import type { LucideIcon } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "~/shared/lib/cn";

/** Page title row: what this is, one line of context, and what can be done here. */
export function PageHeader({
  title,
  description,
  actions,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
      <div className="grid min-w-0 gap-1">
        <h1 className="display text-[1.625rem] leading-tight">{title}</h1>
        {description && <div className="text-ink-2">{description}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

export const Page = ({ className, ...rest }: ComponentProps<"div">) => (
  <div
    className={cn(
      "mx-auto grid w-full max-w-6xl content-start gap-6 p-4 sm:p-6",
      className,
    )}
    {...rest}
  />
);

export const Panel = ({ className, ...rest }: ComponentProps<"section">) => (
  <section
    className={cn("min-w-0 rounded-lg bg-surface shadow-raised", className)}
    {...rest}
  />
);

export function PanelHeader({
  title,
  description,
  children,
}: {
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
      <div>
        <h2 className="font-medium">{title}</h2>
        {description && <p className="text-sm text-ink-3">{description}</p>}
      </div>
      {children}
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
  className,
  wholePage = false,
}: {
  icon: LucideIcon;
  title: string;
  /** Set when this replaces the page, so that its title is the page's heading. */
  wholePage?: boolean;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  const Title = wholePage ? "h1" : "p";
  return (
    <div
      className={cn(
        "grid justify-items-center gap-3 px-6 py-14 text-center",
        className,
      )}
    >
      <Icon className="size-6 text-ink-3" strokeWidth={1.5} aria-hidden />
      <div className="grid gap-1">
        <Title className="font-medium">{title}</Title>
        {children && (
          <div className="mx-auto max-w-prose text-ink-2">{children}</div>
        )}
      </div>
      {action}
    </div>
  );
}

export const Skeleton = ({ className }: { className?: string }) => (
  <div
    aria-hidden
    className={cn("animate-pulse rounded-md bg-tint", className)}
  />
);

/** Scrolls sideways on narrow screens instead of breaking the page. */
export const Table = ({ className, ...rest }: ComponentProps<"table">) => (
  <div className="overflow-x-auto">
    <table
      className={cn("w-full border-collapse text-left", className)}
      {...rest}
    />
  </div>
);
export const Th = ({ className, ...rest }: ComponentProps<"th">) => (
  <th
    className={cn(
      "whitespace-nowrap px-4 py-2.5 text-sm font-medium text-ink-3",
      className,
    )}
    {...rest}
  />
);
export const Td = ({ className, ...rest }: ComponentProps<"td">) => (
  <td
    className={cn("border-t border-line px-4 py-3 align-top", className)}
    {...rest}
  />
);

export function Notice({
  tone = "info",
  className,
  ...rest
}: ComponentProps<"div"> & { tone?: "info" | "warning" | "error" }) {
  return (
    <div
      role={tone === "error" ? "alert" : undefined}
      className={cn(
        "rounded-md px-3.5 py-2.5 text-ink",
        tone === "info" && "bg-accent-wash",
        tone === "warning" && "bg-blocked-wash",
        tone === "error" && "bg-fail-wash",
        className,
      )}
      {...rest}
    />
  );
}

export const Code = ({ className, ...rest }: ComponentProps<"code">) => (
  <code
    className={cn(
      "rounded-sm bg-tint px-1.5 py-0.5 font-mono text-[0.8125em] [overflow-wrap:anywhere]",
      className,
    )}
    {...rest}
  />
);
