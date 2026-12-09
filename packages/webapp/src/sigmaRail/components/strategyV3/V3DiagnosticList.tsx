import type { V3Diagnostic } from "./v3Document";

/**
 * Validator diagnostics, shown next to the part of the document they point at. Each reads as the
 * served message alone; the document path is kept as data-diagnostic-path, for tracing (#845, #851); data-path stays unique to the fields.
 */
export function V3DiagnosticList({ diagnostics }: { diagnostics: V3Diagnostic[] }) {
  if (diagnostics.length === 0) return null;
  return (
    <ul role="alert" className="space-y-0.5 rounded border border-warn/30 bg-warn-soft px-2 py-1.5 text-[11px] text-warn">
      {diagnostics.map((d, i) => (
        // The path is kept only as data-diagnostic-path, for tracing: as a title it would become the
        // accessible name, and a screen reader would read the path instead of the message (#851).
        <li key={`${d.path}-${d.code}-${i}`} data-diagnostic-path={d.path}>
          {d.message}
        </li>
      ))}
    </ul>
  );
}
