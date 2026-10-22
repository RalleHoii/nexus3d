import { useQuery } from "@tanstack/react-query";

import { api, type Role } from "../api/client";

/** The sign-in state, shared by the gate and everything that depends on the role. */
export function useSession() {
  return useQuery({
    queryKey: ["session"],
    queryFn: ({ signal }) => api.session(signal),
    staleTime: Infinity,
  });
}

const RANK: Record<Role, number> = { viewer: 0, operator: 1, admin: 2 };

export const ROLE_LABEL: Record<Role, string> = {
  viewer: "Viewer",
  operator: "Operator",
  admin: "Administrator",
};

export function allows(role: Role, needed: Role): boolean {
  return RANK[role] >= RANK[needed];
}

/** The signed-in role; viewer while unknown, so nothing is offered by mistake. */
export function useRole(): Role {
  const { data } = useSession();
  return data?.role ?? "viewer";
}

/** What the signed-in role may do in the console (the server checks it again, ADR 0020). */
export function useCan(): { change: boolean; admin: boolean; role: Role } {
  const role = useRole();
  return { change: allows(role, "operator"), admin: role === "admin", role };
}
