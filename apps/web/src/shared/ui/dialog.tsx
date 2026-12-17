import { X } from "lucide-react";
import { Dialog as Radix } from "radix-ui";
import type { ReactNode } from "react";
import { buttonStyle } from "./button";

type DialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: ReactNode;
  children: ReactNode;
};

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
}: DialogProps) {
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-40 bg-black/45" />
        <Radix.Content
          className="fixed left-1/2 top-1/2 z-50 grid max-h-[calc(100dvh-2rem)] w-[min(32rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 gap-5 overflow-y-auto rounded-xl bg-surface p-6 shadow-floating focus:outline-none"
          {...(description ? {} : { "aria-describedby": undefined })}
        >
          <div className="grid gap-1.5 pr-8">
            <Radix.Title className="display text-2xl leading-tight">
              {title}
            </Radix.Title>
            {description && (
              <Radix.Description className="text-ink-2">
                {description}
              </Radix.Description>
            )}
          </div>
          {children}
          <Radix.Close
            className={buttonStyle({
              tone: "ghost",
              size: "icon",
              className: "absolute right-4 top-4",
            })}
            aria-label="Close"
          >
            <X aria-hidden />
          </Radix.Close>
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

export const DialogActions = ({ children }: { children: ReactNode }) => (
  <div className="flex flex-wrap justify-end gap-2">{children}</div>
);
