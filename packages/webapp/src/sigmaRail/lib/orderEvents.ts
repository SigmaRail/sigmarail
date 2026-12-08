/**
 * The orders log from LEAN's order events (#578): one row per order with its latest status. LEAN
 * records an event per change (submitted, partially filled, filled, cancelled), so listing events
 * shows each order two or more times.
 */

type Row = Record<string, unknown>;

const num = (v: unknown): number | null => {
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() ? Number(v) : NaN;
  return Number.isFinite(n) ? n : null;
};

/** An event's order: its `orderId`, else the order part of its `id` ("<algo>-<order>-<event>"). */
function orderKey(row: Row): string | null {
  if (row.orderId != null && row.orderId !== "") return String(row.orderId);
  const id = typeof row.id === "string" ? row.id.split("-") : [];
  return id.length >= 3 ? id.slice(0, -1).join("-") : null;
}

/** Which of two events of one order is later: by event number, else by time, else list order. */
function isLater(next: Row, current: Row): boolean {
  const a = num(next.orderEventId);
  const b = num(current.orderEventId);
  if (a != null && b != null && a !== b) return a > b;
  const ta = num(next.time);
  const tb = num(current.time);
  if (ta != null && tb != null && ta !== tb) return ta > tb;
  return true;
}

/**
 * One row per order, in the order each first appears, holding its latest event. A row with no
 * order id is kept as it is (it can't be grouped, so it is not merged with anything).
 */
export function latestOrderEvents(rows: unknown[]): Row[] {
  const out: Row[] = [];
  const at = new Map<string, number>();
  for (const raw of rows) {
    if (!raw || typeof raw !== "object") continue;
    const row = raw as Row;
    const key = orderKey(row);
    if (key == null) {
      out.push(row);
      continue;
    }
    const i = at.get(key);
    if (i == null) {
      at.set(key, out.length);
      out.push(row);
    } else if (isLater(row, out[i]!)) {
      out[i] = row;
    }
  }
  return out;
}
