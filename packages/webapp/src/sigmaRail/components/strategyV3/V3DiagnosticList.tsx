import { inProblemGroup, type V3Diagnostic, type V3ProblemGroup } from "./v3Document";

/**
 * Validator diagnostics, shown next to the part of the document they point at. Each reads as the
 * served message alone; the document path is kept as data-diagnostic-path, for tracing (#845, #851); data-path stays unique to the fields.
 * Diagnostics in a served problem group show under its title, as one thing to do (#863).
 */
export function V3DiagnosticList({ diagnostics, groups = [] }: { diagnostics: V3Diagnostic[]; groups?: V3ProblemGroup[] }) {
  if (diagnostics.length === 0) return null;
  const grouped = groups
    .map((group) => ({ group, members: diagnostics.filter((d) => inProblemGroup(d, group)) }))
    .filter((g) => g.members.length > 0);
  const loose = diagnostics.filter((d) => !grouped.some((g) => g.members.includes(d)));
  const item = (d: V3Diagnostic, i: number) => (
    // The path is kept only as data-diagnostic-path, for tracing: as a title it would become the
    // accessible name, and a screen reader would read the path instead of the message (#851).
    <li key={`${d.path}-${d.code}-${i}`} data-diagnostic-path={d.path}>
      {d.message}
    </li>
  );
  return (
    <ul role="alert" className="space-y-0.5 rounded border border-warn/30 bg-warn-soft px-2 py-1.5 text-[11px] text-warn">
      {grouped.map(({ group, members }) => (
        <li key={`${group.path}-${group.code}`} data-testid="problem-group" data-diagnostic-path={group.path}>
          <span className="font-semibold" title={group.meaning}>
            {group.title}
          </span>
          <ul className="list-disc pl-4">{members.map(item)}</ul>
        </li>
      ))}
      {loose.map(item)}
    </ul>
  );
}
