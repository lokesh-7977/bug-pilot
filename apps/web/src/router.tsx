import { QueryCache, QueryClient } from "@tanstack/react-query";
import { createRouter } from "@tanstack/react-router";
import { setupRouterSsrQueryIntegration } from "@tanstack/react-router-ssr-query";
import { getGlobalStartContext } from "@tanstack/react-start";
import { ApiError, isSignedOut } from "~/shared/api/client";
import { PageError, PageNotFound, PagePending } from "~/shared/ui/page-states";
import { routeTree } from "./routeTree.gen";

export function getRouter() {
  const queryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error) => {
        if (typeof window === "undefined" || !isSignedOut(error)) return;
        const here = window.location.pathname + window.location.search;
        if (!here.startsWith("/sign-in")) {
          window.location.assign(`/sign-in?next=${encodeURIComponent(here)}`);
        }
      },
    }),
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        // A 4xx answer will not change by asking again.
        retry: (count, error) =>
          count < 2 &&
          !(
            error instanceof ApiError &&
            error.status < 500 &&
            error.status !== 429
          ),
      },
    },
  });

  const router = createRouter({
    routeTree,
    context: { queryClient },
    defaultPreload: "intent",
    defaultPreloadStaleTime: 0,
    defaultPendingComponent: PagePending,
    defaultErrorComponent: PageError,
    defaultNotFoundComponent: PageNotFound,
    scrollRestoration: true,
    ssr: {
      nonce: (getGlobalStartContext() as { nonce?: string } | undefined)?.nonce,
    },
  });
  setupRouterSsrQueryIntegration({ router, queryClient });
  return router;
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof getRouter>;
  }
}
