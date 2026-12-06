import {
  tokenize,
  parseExpressionToFilterRow,
  parseExpressionToFilterRows,
  formatFilterRowToExpression,
  validateFilterExpression,
  valueCompletionContext,
  expressionNeedsJoin,
  BAR_OFFSET_REMOVED,
} from "./formulaParser";

describe("removed bar-offset syntax (#369)", () => {
  const fields: any[] = [
    { name: "close", prefixed_name: "px.close" },
    { name: "high", prefixed_name: "px.high" },
  ];

  it.each(["px.close[-1] > px.high", "px.close > px.high[1]", "px.close[0] > 5", "px.close[-1 > 5", "px.close[-1] + > 5"])(
    "rejects %s and points to lag",
    (expr) => {
      const { row, error } = parseExpressionToFilterRow(expr);
      expect(row).toBeNull();
      expect(error).toBe(BAR_OFFSET_REMOVED);
      expect(error).toContain("lag(field, n)");
      expect(validateFilterExpression(expr, fields).valid).toBe(false);
    },
  );

  it("emits no offset on plain columns", () => {
    const { row, error } = parseExpressionToFilterRow("px.close > px.high");
    expect(error).toBeNull();
    expect(row!.left).toEqual({ type: "col", name: "close" });
    expect(formatFilterRowToExpression(row!)).toBe("close > high");
  });
});

describe("quoted string literals", () => {
  const fields: any[] = [{ name: "exchange", prefixed_name: "px.exchange", type: "LowCardinality(String)" }];

  it("parses industry != \"Biotechnology\" as neq", () => {
    const { row, error } = parseExpressionToFilterRow('industry != "Biotechnology"');
    expect(error).toBeNull();
    expect(row?.op).toBe("neq");
    expect(row?.right).toEqual({ type: "lit", value: "Biotechnology" });
    expect(formatFilterRowToExpression(row!)).toBe('industry != "Biotechnology"');
  });

  it("parses exchange = \"NYSE\" as a string literal", () => {
    const { row, error } = parseExpressionToFilterRow('exchange = "NYSE"');
    expect(error).toBeNull();
    expect(row?.op).toBe("eq");
    expect(row?.right).toEqual({ type: "lit", value: "NYSE" });
    expect(validateFilterExpression('exchange = "NYSE"', fields).valid).toBe(true);
  });

  it("detects value completion after =", () => {
    const typed = "exchange=ny";
    const ctx = valueCompletionContext(typed, typed.length);
    expect(ctx).toEqual({ fieldName: "exchange", prefix: "ny", replaceFrom: typed.length - 2 });
  });

  it("detects value completion with opening quote", () => {
    const text = 'sector = "Tech';
    const ctx = valueCompletionContext(text, text.length);
    expect(ctx?.fieldName).toBe("sector");
    expect(ctx?.prefix).toBe("Tech");
  });

  it("completes the last field= clause when the field is repeated", () => {
    const text = 'exchange="NYSE" or exchange=n';
    const ctx = valueCompletionContext(text, text.length);
    expect(ctx?.fieldName).toBe("exchange");
    expect(ctx?.prefix).toBe("n");
  });
});

describe("repeated field / and-or expressions", () => {
  const fields: any[] = [
    { name: "exchange", prefixed_name: "px.exchange", type: "LowCardinality(String)" },
    { name: "sector", prefixed_name: "px.sector", type: "String" },
  ];

  it("parses exchange = \"NYSE\" or exchange = \"NASDAQ\" as two rows", () => {
    const parsed = parseExpressionToFilterRows(
      'exchange = "NYSE" or exchange = "NASDAQ"',
    );
    expect(parsed.error).toBeNull();
    expect(parsed.join).toBe("or");
    expect(parsed.rows).toHaveLength(2);
    expect(parsed.rows[0]?.right).toEqual({ type: "lit", value: "NYSE" });
    expect(parsed.rows[1]?.right).toEqual({ type: "lit", value: "NASDAQ" });
    expect(validateFilterExpression('exchange = "NYSE" or exchange = "NASDAQ"', fields).valid).toBe(true);
  });

  it("joins a second field insert after a quoted value", () => {
    expect(expressionNeedsJoin('exchange="NYSE"')).toBe(true);
    expect(expressionNeedsJoin('exchange="NYSE" or')).toBe(false);
    expect(expressionNeedsJoin("rs_rating >= 80")).toBe(true);
  });
});