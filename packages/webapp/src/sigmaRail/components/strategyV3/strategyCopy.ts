import { fetchBacktestSpecDetail, saveBacktestSpec } from "../../api/backtests";
import { ApiError } from "../../api/httpErrors";
import { isV3Document, type V3Document } from "./v3Document";
import { canonical } from "./v3Merge";

export function newStrategyIrId(): string {
  return `strat-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

/** The server's two answers to a save, without the hash it replaces, of an ID it already has. */
const ALREADY_SAVED = new Set(["hash_required", "conflict"]);

/** The document the server keeps under an ID, or null when this workspace has none there. */
async function readBack(irId: string) {
  try {
    return await fetchBacktestSpecDetail(irId);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

/**
 * One copy of a saved strategy, made however many times "Create copy" is pressed (#1402). Every
 * press saves the document first read, under the same new ID, so a save that arrived without its
 * answer can't become a second copy: the server refuses the ID, and that copy is read back. If it
 * arrived under a name since changed, it is given the new one. When the ID is another strategy's,
 * the copy takes a new one, once a press, and keeps it. Each press resolves to the copy's ID.
 */
export function startCopy(sourceId: string): (name: string) => Promise<string> {
  let newId = newStrategyIrId();
  let source: V3Document | null = null;
  return async (name) => {
    if (!source) {
      const detail = await fetchBacktestSpecDetail(sourceId);
      if (detail.schema_status !== "v3" || !isV3Document(detail.spec)) {
        throw new Error("Only version 3 strategies can be copied.");
      }
      source = detail.spec;
    }
    const copy: V3Document = { ...source, name };
    const save = (expectedHash?: string) =>
      saveBacktestSpec({
        ir_id: newId,
        title: name,
        spec: copy as unknown as Record<string, unknown>,
        expected_hash: expectedHash,
      });
    try {
      await save();
    } catch (refused) {
      if (!(refused instanceof ApiError) || !ALREADY_SAVED.has(refused.code ?? "")) throw refused;
      const arrived = await readBack(newId);
      if (!arrived || !isV3Document(arrived.spec) || canonical({ ...arrived.spec, name }) !== canonical(copy)) {
        newId = newStrategyIrId();
        await save();
      } else if (arrived.spec.name !== name) {
        await save(arrived.ir_content_hash ?? undefined);
      }
    }
    return newId;
  };
}
