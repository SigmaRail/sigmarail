import { fetchAsOfRange } from "../api/screens";

/**
 * One query for the loaded session list (#604): every caller shares this key and freshness, so a
 * page that shows several date pickers asks for the list (about 95 KB) once, not once per key.
 */
export const AS_OF_RANGE_QUERY = {
  queryKey: ["as-of-range"] as const,
  queryFn: () => fetchAsOfRange(10000),
  staleTime: 5 * 60_000,
};
