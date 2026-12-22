import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, type LinkProps, useRouter } from "@tanstack/react-router";
import { useServerFn } from "@tanstack/react-start";
import {
  Bug,
  ChevronsUpDown,
  Folder,
  GitPullRequestArrow,
  Layers,
  LayoutGrid,
  LogOut,
  type LucideIcon,
  Play,
  Plug,
  Plus,
  Settings,
  UserRound,
} from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { type ReactNode, useEffect, useRef } from "react";
import { approvalStatus, approvalsQuery } from "~/features/approvals/queries";
import { meQuery } from "~/features/auth/queries";
import { signOut } from "~/features/auth/session.functions";
import {
  isLive,
  isMoving,
  outcomeOf,
  type RunSummary,
  runsQuery,
} from "~/features/runs/queries";
import { useNow } from "~/shared/lib/hooks";
import { setTheme, THEMES, type Theme, useTheme } from "~/shared/lib/theme";
import { Brand } from "~/shared/ui/brand";
import { ActivityGlyph, StatusIcon, statusLook } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";

const item =
  "flex h-9 items-center gap-2.5 rounded-md px-2.5 text-rail-ink-2 transition-colors hover:bg-rail-raised hover:text-rail-ink aria-[current=page]:bg-rail-raised aria-[current=page]:text-rail-ink";

function NavItem({
  to,
  icon: Icon,
  children,
  aside,
}: {
  to: LinkProps["to"];
  icon: LucideIcon;
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <li>
      <Link to={to} className={item} activeProps={{ "aria-current": "page" }}>
        <Icon className="size-4 shrink-0" strokeWidth={1.75} aria-hidden />
        <span className="flex-1">{children}</span>
        {aside}
      </Link>
    </li>
  );
}

/** Says when a run ends, whatever page is open. Runs that ended earlier stay silent. */
function useRunEndings(runs: RunSummary[] | undefined) {
  const live = useRef(new Set<string>());
  useEffect(() => {
    for (const run of runs ?? []) {
      if (isLive(run.status)) live.current.add(run.id);
      else if (live.current.delete(run.id))
        toast(`${run.objective}: ${statusLook(outcomeOf(run)).label}`);
    }
  }, [runs]);
}

export function Sidebar() {
  const now = useNow(30_000);
  const { data: runs } = useInfiniteQuery(runsQuery());
  const { data: approvals } = useQuery(approvalsQuery);
  const recent = runs?.pages[0]?.slice(0, 5) ?? [];
  useRunEndings(runs?.pages[0]);
  const active = recent.some((run) => isMoving(run.status));
  const waiting =
    approvals?.filter((entry) => approvalStatus(entry, now) === "proposed")
      .length ?? 0;

  return (
    <div className="flex h-full flex-col text-rail-ink">
      <div className="flex h-14 shrink-0 items-center border-b border-rail-line px-4">
        <Link to="/overview" className="rounded-sm">
          <Brand />
        </Link>
      </div>

      <nav aria-label="Main" className="min-h-0 flex-1 overflow-y-auto p-2.5">
        <ul className="grid gap-0.5">
          <NavItem to="/overview" icon={LayoutGrid}>
            Overview
          </NavItem>
          <NavItem to="/projects" icon={Folder}>
            Projects
          </NavItem>
          <NavItem
            to="/runs"
            icon={Play}
            aside={
              active && (
                <>
                  <ActivityGlyph />
                  <span className="sr-only">A run is in progress</span>
                </>
              )
            }
          >
            Runs
          </NavItem>
          <NavItem to="/findings" icon={Bug}>
            Findings
          </NavItem>
          <NavItem to="/suites" icon={Layers}>
            Test suites
          </NavItem>
          {waiting > 0 && (
            <NavItem
              to="/approvals"
              icon={GitPullRequestArrow}
              aside={
                <span className="font-mono text-xs">
                  {waiting}
                  <span className="sr-only"> waiting for a decision</span>
                </span>
              }
            >
              Approvals
            </NavItem>
          )}
          <NavItem to="/integrations" icon={Plug}>
            Integrations
          </NavItem>
          <NavItem to="/settings" icon={Settings}>
            Settings
          </NavItem>
        </ul>

        <h2 className="px-2.5 pb-1.5 pt-6 text-sm text-rail-ink-2">
          Recent runs
        </h2>
        <Link
          to="/runs/new"
          className="mb-1 flex h-9 items-center gap-2.5 rounded-md border border-rail-line bg-rail-raised/60 px-2.5 transition-colors hover:bg-rail-raised"
        >
          <Plus className="size-4" aria-hidden />
          New run
        </Link>
        <ul className="grid gap-0.5">
          {recent.map((run) => (
            <li key={run.id} className="min-w-0">
              <Link
                to="/runs/$runId"
                params={{ runId: run.id }}
                className="flex items-start gap-2.5 rounded-md px-2.5 py-2 transition-colors hover:bg-rail-raised aria-[current=page]:bg-rail-raised"
                activeProps={{ "aria-current": "page" }}
              >
                <span className="mt-0.5 grid w-4 shrink-0 place-items-center">
                  {isMoving(run.status) ? (
                    <ActivityGlyph />
                  ) : (
                    <StatusIcon status={outcomeOf(run)} className="size-3.5" />
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block truncate">{run.objective}</span>
                  <span className="block truncate text-sm text-rail-ink-2">
                    {run.project_name}, <Time value={run.created_at} relative />
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <AccountMenu />
    </div>
  );
}

const THEME_NAMES: Record<Theme, string> = {
  system: "Match system",
  light: "Light",
  dark: "Dark",
};
const menuItem =
  "flex h-8 cursor-pointer select-none items-center gap-2 rounded-sm px-2 outline-none data-highlighted:bg-tint";

function AccountMenu() {
  const { data: me } = useQuery(meQuery);
  const client = useQueryClient();
  const router = useRouter();
  const leave = useServerFn(signOut);
  const theme = useTheme();

  const handleSignOut = async () => {
    try {
      await leave();
      client.clear();
      await router.navigate({ to: "/sign-in" });
    } catch (error) {
      toastError(error);
    }
  };

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger className="flex h-14 shrink-0 items-center gap-2.5 border-t border-rail-line px-4 text-left transition-colors hover:bg-rail-raised">
        <span
          aria-hidden
          className="grid size-7 place-items-center rounded-md bg-rail-raised text-sm font-medium uppercase"
        >
          {me?.name.charAt(0)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate">{me?.name}</span>
          <span className="block truncate text-xs text-rail-ink-2">
            {me?.email ?? "Account"}
          </span>
        </span>
        <ChevronsUpDown className="size-4 text-rail-ink-2" aria-hidden />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          side="top"
          align="start"
          sideOffset={6}
          className="z-50 w-52 rounded-lg bg-surface p-1.5 text-ink shadow-floating"
        >
          <DropdownMenu.Label className="px-2 py-1 text-sm text-ink-3">
            Theme
          </DropdownMenu.Label>
          <DropdownMenu.RadioGroup
            value={theme}
            onValueChange={(value) => setTheme(value as Theme)}
          >
            {THEMES.map((value) => (
              <DropdownMenu.RadioItem
                key={value}
                value={value}
                className={menuItem}
                onSelect={(event) => event.preventDefault()}
              >
                <span className="grid size-3.5 place-items-center rounded-full border border-line-strong">
                  <DropdownMenu.ItemIndicator className="size-2 rounded-full bg-ink" />
                </span>
                {THEME_NAMES[value]}
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
          <DropdownMenu.Separator className="my-1.5 h-px bg-line" />
          <DropdownMenu.Item className={menuItem} asChild>
            <Link to="/settings" search={{ tab: "account" }}>
              <UserRound className="size-4" aria-hidden />
              Your account
            </Link>
          </DropdownMenu.Item>
          <DropdownMenu.Item className={menuItem} onSelect={handleSignOut}>
            <LogOut className="size-4" aria-hidden />
            Sign out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
