import { fetchFields, fetchPresets, fetchSavedScreens, fetchTemplate, fetchTemplates } from "../api/screens";

// One query key per screens catalog list, so every panel that needs a list shares one request
// and one cache entry instead of asking for the same list under different keys (#604).

export const SCREEN_FIELDS_QUERY = {
  queryKey: ["screen-fields"] as const,
  queryFn: () => fetchFields(),
  staleTime: 5 * 60_000,
};

export const SCREEN_TEMPLATES_QUERY = {
  queryKey: ["screen-templates"] as const,
  queryFn: () => fetchTemplates(),
  staleTime: 10 * 60_000,
};

export const SCREEN_PRESETS_QUERY = {
  queryKey: ["screen-presets"] as const,
  queryFn: () => fetchPresets(),
  staleTime: 10 * 60_000,
};

export const SAVED_SCREENS_QUERY = {
  queryKey: ["saved-screens"] as const,
  queryFn: () => fetchSavedScreens(),
  staleTime: 60_000,
};

/**
 * One template's definition. Studio's address handling and the Screens page share this key, so a
 * template named by the address is fetched once per page (#416).
 */
export const screenTemplateDetailQuery = (id: string) => ({
  queryKey: ["screen-template-detail", id] as const,
  queryFn: () => fetchTemplate(id),
  staleTime: 10 * 60_000,
});
