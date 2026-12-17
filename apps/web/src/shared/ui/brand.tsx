import { cn } from "~/shared/lib/cn";

/** BugPilot's own mark: a beetle whose shell holds a compass needle. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      className={cn("size-6", className)}
      aria-hidden="true"
    >
      <path
        d="M8.2 5.2 6.4 2.8M15.8 5.2l1.8-2.4M4.6 10.5 1.8 9.3M19.4 10.5l2.8-1.2M4.6 15.8 2 17.6M19.4 15.8l2.6 1.8"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
      <ellipse
        cx="12"
        cy="13"
        rx="7.3"
        ry="8.6"
        stroke="currentColor"
        strokeWidth="1.7"
      />
      <path d="m12 7.6 2.7 6.1L12 18.4l-2.7-4.7L12 7.6Z" fill="currentColor" />
    </svg>
  );
}

export const Brand = ({ className }: { className?: string }) => (
  <span
    className={cn(
      "inline-flex items-center gap-2 text-lg font-semibold tracking-tight",
      className,
    )}
  >
    <Mark />
    BugPilot
  </span>
);
