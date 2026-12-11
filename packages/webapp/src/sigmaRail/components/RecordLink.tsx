/** The design records' index: a record's number links there, where each has its file (ADR 0101's cites). */
export const RECORDS_INDEX = "https://github.com/SigmaRail/sigmarail/blob/main/docs/adr/README.md";

/** A cited record: "ADR 0098 rule 3", linked to the records' index; anything else as written. */
export function RecordLink({
  record,
  rule,
  className = "text-accent hover:underline",
}: {
  record: string;
  rule?: string | null;
  className?: string;
}) {
  const label = rule ? ` rule ${rule}` : "";
  if (/^\d{4}$/.test(record)) {
    return (
      <a href={RECORDS_INDEX} target="_blank" rel="noreferrer" className={className}>
        ADR {record}
        {label}
      </a>
    );
  }
  return (
    <span>
      {record}
      {label}
    </span>
  );
}
