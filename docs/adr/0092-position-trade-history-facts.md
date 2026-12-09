# 0092. Positions record their trims and the size of their entries

- **Status:** Accepted (2026-12-08), by the Lead (ADR 0065 rule 8): additions only, scope-critic and spec-checker clean, reviewed by the Risk reviewer on #761.
- **Date:** 2026-12-08
- **Context doc:** [strategy-expression-architecture.md](../architecture/strategy-expression-architecture.md), section 4.2 (namespaces). Adds state fields, as [0012](0012-strategy-state.md) requires. Extends [0044](0044-pyramid-fields.md), which records entries the same way, to sales and to quantities.
- **Need:** #33 M3, the all-slots MVP (#267), through the rule design passes for Risk (#761, step 2) and Portfolio (#773, step 2, gap rank 4). Five decisions can't be written today:
  - Risk C1, move the stop to breakeven after the first partial sale;
  - Risk C2, start trailing after the first partial sale;
  - Risk C3, sell a third of the **original** position at each level;
  - Risk A3, keep an add's risk no larger than the first lot's (with `pos.open_risk`, ADR 0091);
  - Portfolio C1, make each add smaller than the last.

  Limits #755 (one stop per position) and #756 (one R per position) stay open: this record lets a rule compute the first lot's risk, but it adds no per-lot stop or R.
- **Cost:** none stored in the warehouse. The state book keeps four numbers more per open position, and nothing per order. They are persisted with live state (0012). Four field definitions with Spec text (0082), and one focused runtime test per field.

## Decision

1. **A trim is a decision at which the position is smaller than at the previous decision, and still open.** The runtime aligns the book with the broker once per decision, as one net quantity change per symbol (`runtime.py`, `_reconcile`). A net decrease that leaves shares held counts as one trim.
   - The sale can come from any slot's order, or from a partial fill of the attached stop, which the book sees only as a quantity change.
   - Several sales between two decisions count once. With daily decisions, that is one session's sales.
   - A decrease to zero is a close, not a trim.
   - A sale and a buy that net to an increase between two decisions count as no trim. Today one order per symbol per decision makes this possible only when an attached stop fills partly on the same session as an add.
2. **New `pos` fields,** read wherever `pos` is read:

   | Field | Meaning |
   |---|---|
   | `trim_count` | trims since the position opened, by any slot's sale or a partial fill of the attached stop |
   | `first_entry_quantity` | shares bought by the first entry, all its fills: the quantity 0044 already records for each entry (`_record_entry`) |
   | `last_entry_quantity` | shares bought by the latest entry. Equal to `first_entry_quantity` until the first add |
   | `peak_quantity` | the most shares the position has held since it opened |

   - Trims don't change the entry fields, and an add doesn't change `trim_count`.
   - A full close clears all four (0012 resets).
3. **Splits** multiply the three quantities by the split ratio, as they do `pos.quantity`.
4. **Positions without recorded history** are those opened before this record is built, or adopted from the broker (0044 rule 1). They read as 0044's entry fields do, live and without a latch:
   - While no entry is recorded, `first_entry_quantity` and `last_entry_quantity` read the current `pos.quantity`. When an add is recorded, the first entry takes the quantity held just before it, as 0044 rule 1 starts its entry count. That is the original lot only if nothing was sold before the add.
   - `peak_quantity` is the largest quantity seen since the build, so it reads low for a position trimmed before then.
   - `trim_count` counts from the build.
5. **Live** (0012). The fields are persisted after each decision and restored on restart. The broker can't supply them.

## Why

The methods' gain-protection decisions are keyed to the trader's own earlier actions: "after the first partial sale", "a third of what I bought", "smaller than the last add". The position already counts its entries (0044); counting its sales and the size of its lots completes that record. The rules then compare it with their own thresholds.

Recipes these make exact:
- **Breakeven after the first trim:** `pos.trim_count >= 1` → `set_stop pos.entry_price × (1 + buffer)`. A partial fill of the attached stop also counts as a trim, so the rule fires on it too; teaching says so.
- **A third of the original:** `exit_fraction` = `min(1, pos.peak_quantity ÷ 3 ÷ pos.quantity)`, with `once: position` per level. The cap matters once other sales have shrunk the position.
  - Risk's actions remain fractions of what is held (#759).
  - A fraction applies to the position's shares only when Portfolio sets no new target for the stock at that decision (0081). With a Portfolio weight target it scales the weight. With a share target it sells floor(shares × fraction) of that target. So Portfolio's entry and add rules need their guards (`not pos.is_open`, or the add's own condition).
- **Each add smaller:** a Portfolio `target_quantity` of `pos.quantity + 0.66 × pos.last_entry_quantity` on the add rule's condition.
- **The first lot's risk:** `pos.first_entry_quantity × (pos.first_entry_price − pos.initial_stop)`, compared with the position's capital at risk (`pos.open_risk × acct.equity`, ADR 0091).

Rejected alternatives:
- **`original_quantity` instead of `peak_quantity`:** with adds, the "original" is ambiguous. Peak covers "of the full position", and `first_entry_quantity` covers "of the first lot".
- **A per-lot table (every entry's quantity and price):** no decision on #761 or #773 needs more than the first and the latest lot. A list would need list operators the expression language doesn't have.
- **Trims counted per sell order or per fill:** the book sees one net change per symbol per decision, and a partial stop fill arrives with no order. Counting per decision is what the runtime can know. With one decision a session, it's the trader's own unit, one partial sale a day.
- **A flag "has trimmed" instead of a count:** C3 sells at several levels, and the count distinguishes the first trim from the second.
- **`sessions_since_trim` and `highest_high`:** no decision on #761 or #773 reads the time since a sale. A high-based trailing stop (#761 C2) is covered by the highest close for now. Both stay on #761's gap list until a rule needs them.

## Consequences

- **Spec:** four fields in the `pos` catalog: `trim_count`, `first_entry_quantity`, `last_entry_quantity` and `peak_quantity`. Each has a title, a unit (`count` or `shares`) and a meaning (0082). Generated schemas and the LEAN subset are regenerated.
- **Runtime:** reconciliation counts a trim when it applies a net decrease that leaves the position open. The entry quantities come from `_record_entry`, and `split` rescales the three quantities. Each field has a focused test on a synthetic run. The tests cover a sale filled in parts, a partial attached-stop fill, an add between two trims, a split, and an adopted position that later adds.
- **Teaching:** the Risk profile (0090) lists the trim facts in Inputs. Limits #755, #756 and #759 are unchanged; each gains a recipe that uses these facts.
- **Unchanged:** the 0044 entry fields, `pos.quantity`, and the report's trades.
