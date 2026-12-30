/**
 * What a measure did since the session before, in a measure's row: the whole sentence on a
 * phone; on a wider screen its first words, with the sentence kept for a screen reader.
 */
export function MeasureState({ words, short, crossed }: { words: string; short: string; crossed: boolean }) {
  const tone = crossed ? "font-medium text-ink" : "text-ink-muted";
  return (
    <>
      <span data-testid="measure-words" className={`col-span-3 text-[11px] sm:sr-only ${tone}`}>{words}</span>
      <span aria-hidden title={words} className={`hidden text-[11px] sm:block ${tone}`}>
        {short}
      </span>
    </>
  );
}
