import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { RoleProvider } from "~/shared/ui/access";
import { projectQuery } from "./queries";

/** For pages that show one test, finding or run of a project. */
export function ProjectRole({
  projectId,
  children,
}: {
  projectId: string;
  children: ReactNode;
}) {
  const { data } = useQuery(projectQuery(projectId));
  return <RoleProvider value={data?.role ?? "viewer"}>{children}</RoleProvider>;
}
