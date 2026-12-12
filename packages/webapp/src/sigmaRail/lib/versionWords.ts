import { formatDateTime } from "./format";
import { shortId } from "../components/IdBadge";

/**
 * A strategy version named by when it was first saved (ADR 0026 rule 7, #1035): "version saved
 * 10 Dec 2026, 23:26", in the viewer's time zone. The hash goes in a Version badge or the hover,
 * never in the words. With no save time on record the words say so; with neither, null.
 *
 * Versions are matched by hash, never by this time: it only names one for a person.
 */
export function versionName(savedAt: string | null | undefined, hash: string | null | undefined): string | null {
  if (savedAt) return `version saved ${formatDateTime(savedAt)}`;
  if (hash) return "version (save time not on record)";
  return null;
}

/**
 * A version as a table value beside a "Version" label (#1035): "saved 10 Dec 2026, 23:26". With no
 * save time on record it gives the short id too, so two versions in one row still read apart.
 */
export function versionCell(savedAt: string | null | undefined, hash: string | null | undefined): string {
  if (savedAt) return `saved ${formatDateTime(savedAt)}`;
  if (hash) return `${shortId(hash)} (save time not on record)`;
  return "not recorded";
}
