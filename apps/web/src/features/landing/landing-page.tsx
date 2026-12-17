import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { cn } from "~/shared/lib/cn";
import { Brand } from "~/shared/ui/brand";
import { buttonStyle } from "~/shared/ui/button";
import {
  SegmentBar,
  SeverityMark,
  Status,
  StatusIcon,
} from "~/shared/ui/status";
import { findings, pages, run, total } from "./example-run";
import { RunWindow } from "./run-window";

const NAV = [
  ["#how", "How a run works"],
  ["#checks", "What it checks"],
  ["#limits", "Limits"],
] as const;

const frame = "mx-auto w-full max-w-[76rem] px-5 sm:px-8";
const heading = "display text-[2rem] leading-[1.12] sm:text-[2.75rem]";

const OpenDashboard = ({ size = "lg" }: { size?: "md" | "lg" }) => (
  <Link to="/overview" className={buttonStyle({ tone: "solid", size })}>
    Open the dashboard
  </Link>
);

export function LandingPage() {
  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-10 focus:bg-surface focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <header
        className={cn(frame, "flex items-center justify-between gap-6 py-5")}
      >
        <Brand />
        <nav
          aria-label="On this page"
          className="hidden gap-7 text-ink-2 md:flex"
        >
          {NAV.map(([href, label]) => (
            <a key={href} href={href} className="hover:text-ink">
              {label}
            </a>
          ))}
        </nav>
        <OpenDashboard size="md" />
      </header>
      <main id="main">
        <Hero />
        <HowItWorks />
        <Evidence />
        <Checks />
        <Limits />
      </main>
      <Closing />
    </>
  );
}

function Hero() {
  return (
    <section className={cn(frame, "pb-20 pt-12 sm:pb-28 sm:pt-20")}>
      <div className="grid items-end gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <h1 className="display text-[2.75rem] leading-[1.02] sm:text-[4.5rem]">
          <span className="block">Give it a URL.</span> Let AI find the bugs.
        </h1>
        <div className="grid gap-6 lg:pb-2">
          <p className="max-w-md text-[1.0625rem] leading-relaxed text-ink-2">
            BugPilot opens your web app in a real browser, tries its pages and
            forms, and shows you proof of every bug it reports.
          </p>
          <div className="flex flex-wrap gap-3">
            <OpenDashboard />
            <a
              href="#how"
              className={buttonStyle({ tone: "quiet", size: "lg" })}
            >
              See how a run works
            </a>
          </div>
        </div>
      </div>
      <figure className="mt-12 sm:mt-16">
        <div className="relative overflow-hidden rounded-xl p-3 sm:p-8 lg:p-12">
          <img
            src="/meadow.webp"
            alt=""
            fetchPriority="high"
            className="absolute inset-0 size-full object-cover dark:brightness-75"
          />
          <RunWindow className="relative" />
        </div>
        <figcaption className="mt-3 max-w-3xl text-sm text-ink-3">
          A real run on a practice shop with bugs planted on purpose. A script
          chose the order of these tests, not an AI model.
        </figcaption>
      </figure>
    </section>
  );
}

function Step({
  title,
  text,
  children,
}: {
  title: string;
  text: string;
  children: ReactNode;
}) {
  return (
    <li className="grid content-start gap-3 border-t border-ink/80 pt-5 dark:border-line-strong">
      <h3 className="text-[1.0625rem] font-medium">{title}</h3>
      <p className="text-[0.9375rem] leading-relaxed text-ink-2">{text}</p>
      <div className="mt-2 text-sm">{children}</div>
    </li>
  );
}

function HowItWorks() {
  return (
    <section id="how" className="border-t bg-surface py-20 sm:py-28">
      <div className={frame}>
        <h2 className={cn(heading, "max-w-2xl")}>
          One run, from address to evidence
        </h2>
        <ol className="mt-12 grid gap-x-8 gap-y-12 sm:grid-cols-2 lg:grid-cols-4">
          <Step
            title="It looks around"
            text="It opens your site in Chromium, follows links, opens menus and notes every form."
          >
            {pages.length} pages and {run.forms} forms found
          </Step>
          <Step
            title="It prepares tests"
            text="It reads the limits of each field and writes values on both sides of them."
          >
            <ul className="grid gap-1.5">
              <li>Postcode: shortest allowed text</li>
              <li>Postcode: shorter than 4 characters</li>
            </ul>
          </Step>
          <Step
            title="It tries them"
            text="AI picks the next test and the browser carries it out. Watch it live, pause it or stop it."
          >
            <SegmentBar
              total={total}
              segments={[
                { tone: "pass", count: run.passed, label: "passed" },
                { tone: "fail", count: run.failed, label: "failed" },
              ]}
            />
            <p className="mt-2">
              {run.passed} passed, {run.failed} failed
            </p>
          </Step>
          <Step
            title="It checks again"
            text="It repeats each problem in a clean browser. Only a problem that comes back counts as verified."
          >
            <span className="flex items-center gap-2">
              <StatusIcon status="verified" />
              {findings.length} of {findings.length} came back
            </span>
          </Step>
        </ol>
      </div>
    </section>
  );
}

function Evidence() {
  return (
    <section className="border-t py-20 sm:py-28">
      <div
        className={cn(
          frame,
          "grid gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)] lg:gap-16",
        )}
      >
        <div className="grid content-start gap-5">
          <h2 className={heading}>Every bug comes with proof</h2>
          <p className="max-w-md text-[1.0625rem] leading-relaxed text-ink-2">
            You get what should have happened, what did happen, the exact values
            used, and a screenshot from each time it was seen.
          </p>
          <p className="max-w-md text-[1.0625rem] leading-relaxed text-ink-2">
            Bugs found in forms also come with a Playwright test you can keep.
            BugPilot never opens a GitHub issue until someone approves it.
          </p>
        </div>
        <div className="rounded-xl bg-surface p-5 shadow-raised sm:p-7">
          <h3 className="display text-2xl leading-tight">
            Wrong input accepted. Postcode: shorter than 4 characters
          </h3>
          <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1">
            <Status status="verified" className="font-medium" />
            <SeverityMark severity="low" />
            <span className="font-mono text-sm text-ink-2">/checkout</span>
          </div>
          <dl className="mt-5 grid gap-5 border-t pt-5 sm:grid-cols-2">
            <div>
              <dt className="text-ink-3">Expected</dt>
              <dd className="mt-1">The form refuses this value and says why</dd>
            </div>
            <div>
              <dt className="text-ink-3">What happened</dt>
              <dd className="mt-1">The page reported success</dd>
            </div>
          </dl>
          <div className="mt-5 grid gap-4 border-t pt-5 sm:grid-cols-2">
            {["First seen", "Repeat check, clean browser"].map(
              (label, index) => (
                <figure key={label}>
                  <img
                    src={`/example/postcode-${index + 1}.webp`}
                    alt="Checkout form of the practice shop with the message Order placed successfully"
                    width={960}
                    height={600}
                    loading="lazy"
                    className="h-auto w-full rounded-md border border-line-strong"
                  />
                  <figcaption className="mt-2 text-sm text-ink-2">
                    {label}
                  </figcaption>
                </figure>
              ),
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

const CHECKS = [
  [
    "Forms",
    "Sends correct and wrong values and reads the answer.",
    "Checkout accepted a postcode that was too short",
  ],
  [
    "Links",
    "Follows links that stay on your site.",
    "The link from /plants to /care-guide answers 404",
  ],
  [
    "Screen sizes",
    "Opens every page at desktop, tablet and phone size.",
    "/cart is 838px wider than a phone screen",
  ],
  [
    "Accessibility",
    "Runs the automated WCAG A and AA rules of axe-core.",
    "Text on /plants/fern has a contrast of 1.87, below 4.5",
  ],
  [
    "Errors",
    "Records script errors and requests that fail.",
    "/plants/cactus asks for an image that does not exist",
  ],
  [
    "Controls",
    "Opens menus and similar controls to see if they respond.",
    null,
  ],
] as const;

function Checks() {
  return (
    <section id="checks" className="border-t bg-surface py-20 sm:py-28">
      <div className={frame}>
        <h2 className={heading}>What it checks</h2>
        <table className="mt-10 block w-full text-left text-[0.9375rem] leading-relaxed md:table">
          <thead className="hidden text-sm text-ink-3 md:table-header-group">
            <tr>
              <th className="w-44 pb-3 font-normal">Area</th>
              <th className="pb-3 pr-8 font-normal">What BugPilot does</th>
              <th className="w-[42%] pb-3 font-normal">
                Found in the example run
              </th>
            </tr>
          </thead>
          <tbody className="block md:table-row-group">
            {CHECKS.map(([name, text, found]) => (
              <tr
                key={name}
                className="grid gap-1 border-t py-4 md:table-row md:py-0"
              >
                <th scope="row" className="font-medium md:py-4 md:align-top">
                  {name}
                </th>
                <td className="text-ink-2 md:py-4 md:pr-8 md:align-top">
                  {text}
                </td>
                <td className="md:py-4 md:align-top">
                  {found ? (
                    <span className="flex gap-2.5">
                      <StatusIcon status="verified" className="mt-1" />
                      {found}
                    </span>
                  ) : (
                    <span className="text-ink-3">Nothing</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const LIMITS = [
  [
    "Finding nothing is not proof",
    "A run covers the pages and tests it got to. The report lists what it left out.",
  ],
  [
    "Local sites only",
    "It opens only addresses that an operator allowed on the server, and only on your own machine for now.",
  ],
  [
    "Forms need your consent",
    "Nothing is submitted unless you choose form testing for that run. Page checks never submit anything.",
  ],
  [
    "AI costs money",
    "Form testing uses an AI model that you choose, with your own key. Every run stops at its spending limit. Page checks use no AI.",
  ],
] as const;

function Limits() {
  return (
    <section id="limits" className="border-t py-20 sm:py-28">
      <div
        className={cn(
          frame,
          "grid gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)] lg:gap-16",
        )}
      >
        <h2 className={heading}>Know its limits</h2>
        <dl className="grid gap-x-10 gap-y-9 sm:grid-cols-2">
          {LIMITS.map(([title, text]) => (
            <div key={title}>
              <dt className="text-[1.0625rem] font-medium">{title}</dt>
              <dd className="mt-2 text-[0.9375rem] leading-relaxed text-ink-2">
                {text}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

function Closing() {
  return (
    <footer className="bg-rail text-rail-ink">
      <div
        className={cn(
          frame,
          "flex flex-wrap items-end justify-between gap-x-12 gap-y-8 py-16 sm:py-20",
        )}
      >
        <p className="display max-w-xl text-[2rem] leading-[1.12] sm:text-[2.75rem]">
          Start with a check of every page. It needs no AI key.
        </p>
        <Link
          to="/overview"
          className={cn(
            buttonStyle({ size: "lg" }),
            "border-transparent bg-rail-ink text-rail hover:bg-white",
          )}
        >
          Open the dashboard
        </Link>
      </div>
      <div className={frame}>
        <div className="border-t border-rail-line py-6">
          <Brand className="text-base" />
        </div>
      </div>
    </footer>
  );
}
