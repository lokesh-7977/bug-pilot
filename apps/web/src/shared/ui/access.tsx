import { createContext, type ReactNode, useContext } from "react";

/** Mirrors GRANTS in bugpilot_core/access.py. The API decides; this only avoids dead buttons. */
export const ROLES = {
  viewer: {
    name: "Viewer",
    about: "Sees everything, changes nothing.",
    grants: ["view"],
  },
  developer: {
    name: "Developer",
    about: "Starts runs. Writes tests and requirements that others approve.",
    grants: ["view", "run", "write"],
  },
  qa: {
    name: "QA engineer",
    about: "Also approves tests, requirements and repairs.",
    grants: ["view", "run", "write", "approve"],
  },
  administrator: {
    name: "Administrator",
    about: "Also manages environments, logins, schedules and people.",
    grants: ["view", "run", "write", "approve", "configure", "manage"],
  },
  owner: {
    name: "Owner",
    about: "Also manages other owners and can delete the workspace.",
    grants: ["view", "run", "write", "approve", "configure", "manage"],
  },
} as const;

export type Role = keyof typeof ROLES;
export type Permission =
  "view" | "run" | "write" | "approve" | "configure" | "manage";

export const can = (role: Role, permission: Permission) =>
  (ROLES[role].grants as readonly Permission[]).includes(permission);

/** The role of the signed-in person in the project on screen. */
const RoleContext = createContext<Role>("owner");
export const RoleProvider = RoleContext.Provider;
export const useRole = () => useContext(RoleContext);

/** Shows its content only to people who may do this. For links; buttons have `needs`. */
export function Allowed({
  needs,
  children,
}: {
  needs: Permission;
  children: ReactNode;
}) {
  return can(useRole(), needs) ? children : null;
}
