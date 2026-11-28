import { useEffect, useState } from "react";
import { fetchAsOfRange, previewIr } from "../../api/screens";
import type { PreviewResponse, UniverseQueryV1 } from "../../types";

export function ScreenerQueryPreview({ query, description = "Runs this exact saved Universe query against the latest available market session." }: {
  query: UniverseQueryV1;
  description?: string;
}) {
  const [asOf, setAsOf] = useState("");
  const [dateLoading, setDateLoading] = useState(true);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setDateLoading(true);
    setAsOf("");
    setError(null);
    void fetchAsOfRange(1).then((dates) => {
      if (active) setAsOf(dates[0] ?? "");
    }).catch((reason: unknown) => {
      if (active) setError(reason instanceof Error ? reason.message : String(reason));
    }).finally(() => {
      if (active) setDateLoading(false);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!asOf) {
      setPreview(null);
      setPreviewLoading(false);
      return;
    }
    let active = true;
    setPreview(null);
    setPreviewLoading(true);
    setError(null);
    void previewIr({ as_of: asOf, spec: query }).then((result) => {
      if (active) setPreview(result);
    }).catch((reason: unknown) => {
      if (active) {
        setPreview(null);
        setError(reason instanceof Error ? reason.message : String(reason));
      }
    }).finally(() => {
      if (active) setPreviewLoading(false);
    });
    return () => { active = false; };
  }, [asOf, query]);

  return <section className="space-y-2 border-t border-line pt-2" aria-label="Screener candidate preview">
    <div className="flex items-center justify-between gap-2">
      <div><h4 className="text-xs font-semibold">Screener preview</h4><p className="text-[10px] text-muted-foreground">{description}</p></div>
      {preview?.as_of ? <span className="font-mono text-[10px] text-muted-foreground">as of {preview.as_of}</span> : null}
    </div>
    {error ? <p className="text-xs text-danger" role="alert">Screener preview unavailable: {error}</p> : null}
    {dateLoading ? <p className="text-xs text-muted-foreground">Finding the latest available market session…</p> : null}
    {previewLoading ? <p className="text-xs text-muted-foreground">Running screener query…</p> : null}
    {!dateLoading && !asOf && !previewLoading && !error ? <p className="text-xs text-muted-foreground">No market dates are available for the screener preview.</p> : null}
    {preview ? <>
      <p className="font-mono text-[10px] text-muted-foreground">{preview.count} candidate{preview.count === 1 ? "" : "s"}</p>
      <div className="overflow-x-auto rounded border border-line">
        <table className="w-full border-collapse text-left text-[11px]" data-testid="canonical-universe-preview-table">
          <thead><tr>{query.select.map((field) => <th key={field} scope="col" className="border-b border-line px-2 py-1.5 font-semibold">{field}</th>)}</tr></thead>
          <tbody>{preview.rows.map((row, index) => <tr key={`${String(row.ticker ?? "row")}-${index}`}>
            {query.select.map((field) => <td key={field} className="border-b border-line/60 px-2 py-1.5 font-mono">{row[field] == null ? "—" : String(row[field])}</td>)}
          </tr>)}
          {preview.rows.length === 0 ? <tr><td className="px-2 py-2 text-muted-foreground" colSpan={Math.max(query.select.length, 1)}>No candidates match this query for the selected session.</td></tr> : null}</tbody>
        </table>
      </div>
    </> : null}
  </section>;
}
