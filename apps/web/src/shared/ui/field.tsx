import { ChevronDown } from "lucide-react";
import { type ComponentProps, type ReactNode, useId } from "react";
import { cn } from "~/shared/lib/cn";

const control =
  "w-full rounded-sm border border-line-strong bg-surface px-3 text-base text-ink transition-shadow placeholder:text-ink-3 focus-visible:border-accent focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-accent/20 disabled:bg-tint disabled:text-ink-3 aria-invalid:border-fail aria-invalid:ring-fail/20";

export const Input = ({ className, ...rest }: ComponentProps<"input">) => (
  <input className={cn(control, "h-9", className)} {...rest} />
);

export const Textarea = ({
  className,
  ...rest
}: ComponentProps<"textarea">) => (
  <textarea
    className={cn(control, "min-h-24 resize-y py-2 leading-relaxed", className)}
    {...rest}
  />
);

export const Select = ({
  className,
  children,
  ...rest
}: ComponentProps<"select">) => (
  <span className={cn("relative block", className)}>
    <select className={cn(control, "h-9 appearance-none pr-8")} {...rest}>
      {children}
    </select>
    <ChevronDown
      className="pointer-events-none absolute right-2.5 top-2.5 size-4 text-ink-3"
      aria-hidden
    />
  </span>
);

type FieldProps = {
  label: ReactNode;
  hint?: ReactNode;
  error?: string;
  className?: string;
  /** Receives the ids that connect the control to its label, hint and error. */
  children: (control: {
    id: string;
    "aria-describedby"?: string;
    "aria-invalid"?: true;
  }) => ReactNode;
};

export function Field({ label, hint, error, className, children }: FieldProps) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={cn("grid content-start gap-1.5", className)}>
      <label htmlFor={id} className="font-medium text-ink">
        {label}
      </label>
      {children({
        id,
        "aria-describedby": described || undefined,
        "aria-invalid": error ? true : undefined,
      })}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-sm text-fail-ink">
          {error}
        </p>
      )}
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-ink-3">
          {hint}
        </p>
      )}
    </div>
  );
}

type ChoiceProps = Omit<ComponentProps<"input">, "type"> & {
  kind: "checkbox" | "radio";
  label: ReactNode;
  hint?: ReactNode;
  /** Draw a border around the whole option. */
  boxed?: boolean;
};

export function Choice({
  kind,
  label,
  hint,
  boxed,
  className,
  ...rest
}: ChoiceProps) {
  const hintId = useId();
  return (
    <label
      className={cn(
        "flex items-start gap-3 has-disabled:cursor-not-allowed",
        boxed &&
          "rounded-lg border border-line-strong bg-surface p-4 transition-colors has-checked:border-ink has-checked:shadow-[inset_0_0_0_1px_var(--ink)] has-disabled:bg-tint/60",
        className,
      )}
    >
      <input
        type={kind}
        className="mt-[3px] size-4 shrink-0 accent-[var(--ink)]"
        aria-describedby={hint ? hintId : undefined}
        {...rest}
      />
      <span className="grid gap-0.5">
        <span className="font-medium text-ink">{label}</span>
        {hint && (
          <span id={hintId} className="text-sm text-ink-2">
            {hint}
          </span>
        )}
      </span>
    </label>
  );
}
