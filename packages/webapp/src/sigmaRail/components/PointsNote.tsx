/** Where a drawn equity curve's points come from, in the served words; nothing when none are served (#1394). */
export function PointsNote({ note }: { note?: string | null }) {
  return note ? (
    <p data-testid="points-note" className="mt-1 text-xs text-muted-foreground">
      {note}
    </p>
  ) : null;
}
