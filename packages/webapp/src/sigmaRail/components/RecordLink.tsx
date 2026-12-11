/** The design records' index: a record's number links there, where each has its file (ADR 0101's cites). */
export const RECORDS_INDEX = "https://github.com/SigmaRail/sigmarail/blob/main/docs/adr/README.md";

const isRecordNumber = (record: string) => /^\d{4}$/.test(record);

/** A cited record's words: "ADR 0098 rule 3" for a record number; anything else as written. */
export function recordLabel(record: string, rule?: string | null): string {
  return `${isRecordNumber(record) ? `ADR ${record}` : record}${rule ? ` rule ${rule}` : ""}`;
}

/** A cited record, linked to the records' index when it is a record number. */
export function RecordLink({ record, rule }: { record: string; rule?: string | null }) {
  if (isRecordNumber(record)) {
    return (
      <a href={RECORDS_INDEX} target="_blank" rel="noreferrer" className="text-accent hover:underline">
        {recordLabel(record, rule)}
      </a>
    );
  }
  return <span>{recordLabel(record, rule)}</span>;
}
