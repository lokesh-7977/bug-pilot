import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { Brand } from "~/shared/ui/brand";

/** The frame of the pages that people see before they are signed in. */
export function AuthPage({
  title,
  intro,
  children,
  footer,
}: {
  title: string;
  intro: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <main className="grid content-between gap-10 p-6 sm:p-10">
        <Link to="/" className="w-fit">
          <Brand />
        </Link>
        <div className="mx-auto grid w-full max-w-sm gap-6">
          <div className="grid gap-2">
            <h1 className="display text-4xl leading-tight">{title}</h1>
            <p className="text-ink-2">{intro}</p>
          </div>
          {children}
        </div>
        <div className="text-sm text-ink-3">{footer}</div>
      </main>
      <img
        src="/meadow.webp"
        alt=""
        className="hidden h-dvh w-full object-cover lg:sticky lg:top-0 lg:block dark:brightness-75"
      />
    </div>
  );
}
