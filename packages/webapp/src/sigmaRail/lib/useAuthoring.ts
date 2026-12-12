import { useQuery } from "@tanstack/react-query";
import { fetchV3Authoring } from "../api/strategyV3";

/** The served authoring document: titles, labels and help. Loaded once and kept for the session. */
export function useAuthoringQuery() {
  return useQuery({ queryKey: ["strategy-v3-authoring"], queryFn: fetchV3Authoring, staleTime: Infinity });
}

/** The served authoring document, or undefined until it loads. */
export function useAuthoring() {
  return useAuthoringQuery().data;
}
