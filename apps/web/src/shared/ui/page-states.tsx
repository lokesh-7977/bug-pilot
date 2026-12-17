import { useQueryErrorResetBoundary } from "@tanstack/react-query";
import {
  type ErrorComponentProps,
  Link,
  useRouter,
} from "@tanstack/react-router";
import { Compass, TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { Button, buttonStyle } from "./button";
import { EmptyState, Page, Skeleton } from "./layout";

export function PagePending() {
  return (
    <Page aria-busy="true">
      <span className="sr-only" role="status">
        Loading
      </span>
      <div className="grid gap-2">
        <Skeleton className="h-7 w-56" />
        <Skeleton className="h-4 w-80 max-w-full" />
      </div>
      <Skeleton className="h-24" />
      <Skeleton className="h-72" />
    </Page>
  );
}

export function PageError({ error }: ErrorComponentProps) {
  const router = useRouter();
  const { reset } = useQueryErrorResetBoundary();
  // Otherwise the query keeps its failed state and trying again would change nothing.
  useEffect(reset, [reset]);
  return (
    <Page>
      <EmptyState
        wholePage
        icon={TriangleAlert}
        title="This page could not be loaded"
        action={
          <Button tone="outline" onClick={() => router.invalidate()}>
            Try again
          </Button>
        }
      >
        {error instanceof Error
          ? error.message
          : "Something unexpected happened."}
      </EmptyState>
    </Page>
  );
}

export function PageNotFound() {
  return (
    <Page>
      <EmptyState
        wholePage
        icon={Compass}
        title="Nothing lives at this address"
        action={
          <Link to="/overview" className={buttonStyle({ tone: "outline" })}>
            Go to overview
          </Link>
        }
      >
        It may have been deleted, or it may belong to someone else.
      </EmptyState>
    </Page>
  );
}

/** The same two pages for when they appear outside the dashboard's own frame. */
export const StandaloneError = (props: ErrorComponentProps) => (
  <main>
    <PageError {...props} />
  </main>
);
export const StandaloneNotFound = () => (
  <main>
    <PageNotFound />
  </main>
);
