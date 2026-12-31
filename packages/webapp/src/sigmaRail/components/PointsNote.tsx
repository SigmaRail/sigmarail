/** The served note under a curve drawn from a run's summary; nothing when none is served (#1394). */
export function PointsNote({ note }: { note?: string | null }) {
  return note ? (
    <p data-testid="points-note" className="mt-1 text-xs text-muted-foreground">
      {note}
    </p>
  ) : null;
}
