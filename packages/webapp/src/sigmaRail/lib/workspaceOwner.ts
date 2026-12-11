import { useCurrentTenantRole } from "@sb/webapp-tenants/hooks/useCurrentTenantRole";

/**
 * Whether the signed-in person owns the active workspace. Only the owner may override a Validator
 * rejection (ADR 0037 rule 4); the backend refuses anyone else, so this only decides what to offer.
 */
export function useIsWorkspaceOwner(): boolean {
  return useCurrentTenantRole() === "OWNER";
}
