import type { PipelineDocument } from "../strategy/StrategyDocument";

type JsonObject = Record<string, unknown>;

function objectValue(value: unknown): JsonObject | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as JsonObject
    : null;
}

function isAuthoredPipeline(value: unknown): value is PipelineDocument {
  const pipeline = objectValue(value);
  return Boolean(pipeline && ("stages" in pipeline || pipeline.slot_rules_version === 1));
}

/**
 * Return the authored strategy document without decompiling its compiled mirror.
 * Canonical documents can arrive either as the dedicated authored field or
 * nested under SigmaRail.Pipeline in older saved strategy envelopes.
 */
export function authoredPipelineFromLoadedSpec(
  loadedSpec: unknown,
  specData: unknown,
): PipelineDocument | null {
  const loaded = objectValue(loadedSpec);
  if (isAuthoredPipeline(loaded?.pipeline_document)) {
    return loaded.pipeline_document;
  }

  const root = objectValue(specData);
  const sigmaRail = objectValue(root?.SigmaRail) ?? objectValue(root?.sigmarail_base);
  return isAuthoredPipeline(sigmaRail?.Pipeline) ? sigmaRail.Pipeline : null;
}
