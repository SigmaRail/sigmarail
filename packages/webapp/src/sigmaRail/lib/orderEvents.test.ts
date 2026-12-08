import { latestOrderEvents } from "./orderEvents";

// Shapes as served for run 4fdebd57: a submitted event, then a filled one, per order.
const ev = (orderId: number, orderEventId: number, status: string, time: number, fillPrice = 0) => ({
  id: `1318464536-${orderId}-${orderEventId}`,
  orderId,
  orderEventId,
  status,
  time,
  fillPrice,
  symbolValue: orderId === 1 ? "BWET" : "MRNA",
  direction: "buy",
});

describe("orders log, one row per order (#578)", () => {
  it("keeps each order once, with its latest event, in first-seen order", () => {
    const rows = latestOrderEvents([
      ev(1, 1, "submitted", 1788354000),
      ev(2, 1, "submitted", 1788354000),
      ev(1, 2, "filled", 1788379200, 463.53),
      ev(2, 2, "filled", 1788379200, 120.5),
    ]);
    expect(rows.map((r) => [r.orderId, r.status, r.fillPrice])).toEqual([
      [1, "filled", 463.53],
      [2, "filled", 120.5],
    ]);
  });

  it("does not let an earlier event that arrives late replace a later one", () => {
    const rows = latestOrderEvents([ev(1, 2, "filled", 1788379200, 463.53), ev(1, 1, "submitted", 1788354000)]);
    expect(rows).toHaveLength(1);
    expect(rows[0]!.status).toBe("filled");
  });

  it("groups by the id when orderId is missing, and keeps rows it can't group", () => {
    const noOrderId = (e: ReturnType<typeof ev>) => ({ ...e, orderId: undefined });
    const rows = latestOrderEvents([noOrderId(ev(3, 1, "submitted", 1)), noOrderId(ev(3, 2, "filled", 2, 10)), { status: "filled" }]);
    expect(rows.map((r) => r.status)).toEqual(["filled", "filled"]);
    expect(rows).toHaveLength(2);
  });

  it("keeps a partial fill behind a later status: summed quantity, weighted price, last fill time", () => {
    const part = (eventId: number, status: string, time: number, fillQuantity: number, fillPrice: number) => ({
      ...ev(5, eventId, status, time, fillPrice),
      fillQuantity,
    });
    const [filled] = latestOrderEvents([part(1, "submitted", 100, 0, 0), part(2, "partiallyFilled", 200, 50, 10), part(3, "filled", 300, 50, 11)]);
    expect(filled).toMatchObject({ status: "filled", fillQuantity: 100, fillPrice: 10.5, time: 300, lastFillTime: 300 });
    const [cancelled] = latestOrderEvents([part(1, "submitted", 100, 0, 0), part(2, "partiallyFilled", 200, -40, 20), part(3, "canceled", 400, 0, 0)]);
    expect(cancelled).toMatchObject({ status: "canceled", fillQuantity: -40, fillPrice: 20, time: 200 });
  });
});
