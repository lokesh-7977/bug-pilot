import type { QueryClient } from "@tanstack/react-query";
import {
  createRootRouteWithContext,
  HeadContent,
  Outlet,
  ScriptOnce,
  Scripts,
} from "@tanstack/react-router";
import { themeScript } from "~/shared/lib/theme";
import { StandaloneNotFound } from "~/shared/ui/page-states";
import { Toaster } from "~/shared/ui/toast";
import { TooltipProvider } from "~/shared/ui/tooltip";
import styles from "~/styles/app.css?url";

export const Route = createRootRouteWithContext<{ queryClient: QueryClient }>()(
  {
    head: () => ({
      meta: [
        { charSet: "utf-8" },
        { name: "viewport", content: "width=device-width, initial-scale=1" },
        { title: "BugPilot" },
        {
          name: "description",
          content:
            "BugPilot opens your web app in a real browser, tests its pages and forms, and shows evidence for every bug it reports.",
        },
      ],
      links: [
        { rel: "stylesheet", href: styles },
        { rel: "icon", type: "image/svg+xml", href: "/icon.svg" },
      ],
    }),
    component: Root,
    notFoundComponent: StandaloneNotFound,
  },
);

function Root() {
  return (
    // The theme script sets data-theme before React takes over.
    <html lang="en" suppressHydrationWarning>
      <head>
        <HeadContent />
      </head>
      <body>
        <ScriptOnce>{themeScript}</ScriptOnce>
        <TooltipProvider delayDuration={250}>
          <Outlet />
          <Toaster />
        </TooltipProvider>
        <Scripts />
      </body>
    </html>
  );
}
