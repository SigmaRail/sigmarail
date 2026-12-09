import type { V3Diagnostic } from "./v3Document";

/**
 * Validator diagnostics, shown next to the part of the document they point at. Each reads as the
 * served message alone; the document path is the hover text, for anyone tracing it (#845).
 */
export function V3DiagnosticList({ diagnostics }: { diagnostics: V3Diagnostic[] }) {
  if (diagnostics.length === 0) return null;
  return (
    <ul role="alert" className="space-y-0.5 rounded border border-warn/30 bg-warn-soft px-2 py-1.5 text-[11px] text-warn">
      {diagnostics.map((d, i) => (
        <li key={`${d.path}-${d.code}-${i}`} title={d.path} data-path={d.path}>
          {d.message}
        </li>
      ))}
    </ul>
  );
}
