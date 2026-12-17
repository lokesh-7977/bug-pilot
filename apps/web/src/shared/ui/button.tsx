import { cva, type VariantProps } from "class-variance-authority";
import { LoaderCircle } from "lucide-react";
import type { ComponentProps } from "react";
import { cn } from "~/shared/lib/cn";
import { can, type Permission, ROLES, useRole } from "./access";

/** Also usable on links: `<Link className={buttonStyle({ tone: "solid" })}>`. */
export const buttonStyle = cva(
  "inline-flex shrink-0 select-none items-center justify-center gap-2 whitespace-nowrap rounded-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      tone: {
        solid: "bg-solid text-solid-ink hover:bg-solid-hover",
        outline:
          "border border-ink/80 bg-surface text-ink hover:bg-tint dark:border-line-strong",
        quiet: "border border-line-strong/60 bg-surface text-ink hover:bg-tint",
        ghost: "text-ink-2 hover:bg-tint hover:text-ink",
        danger:
          "border border-fail/50 bg-surface text-fail-ink hover:bg-fail-wash",
      },
      size: {
        sm: "h-8 px-2.5 text-sm",
        md: "h-9 px-3.5 text-base",
        lg: "h-11 px-5 text-[0.9375rem]",
        icon: "size-8",
      },
    },
    defaultVariants: { tone: "quiet", size: "md" },
  },
);

type ButtonProps = ComponentProps<"button"> &
  VariantProps<typeof buttonStyle> & {
    pending?: boolean;
    /** Switches the button off for people whose role does not allow this. */
    needs?: Permission;
  };

export function Button({
  tone,
  size,
  pending = false,
  needs = "view",
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  const role = useRole();
  const allowed = can(role, needs);
  return (
    <button
      type={type}
      className={cn(buttonStyle({ tone, size }), className)}
      disabled={disabled || pending || !allowed}
      aria-busy={pending || undefined}
      {...rest}
      {...(!allowed && {
        title: `Your role is ${ROLES[role].name}, which does not allow this`,
      })}
    >
      {pending && <LoaderCircle className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}
