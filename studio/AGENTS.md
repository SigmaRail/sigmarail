# SigmaRail Studio contributor notes

## Project boundary

This directory is being retired ([ADR 0028](../docs/adr/0028-application-boundaries.md)). Add no new code here. The application service is `packages/backend/apps/sigmarail_bridge`, the MCP is Apollo MCP in `packages/mcp-server`, and the UI is `packages/webapp/src/sigmaRail`. When a change touches code here, move it as [system-architecture.md §5](../docs/architecture/system-architecture.md) describes.

## Migration rules

- Keep work specific to capabilities implemented in the SigmaRail project family. Do not advertise unported features as working SigmaRail capabilities.
- Keep SQL as SigmaRail core's executable truth. Studio may consume generated schema/lineage contracts and issue validated read-only queries through its data adapter.
- Keep one current SigmaRail wire format. When replacing old SigmaRail identifiers, migrate the owned saved strategy corpus and its fixtures as part of the contract change; do not add dual-format readers or legacy aliases.
- Keep knowledge-base and non-core provider integrations optional and separate from core SigmaRail data.
- Do not carry source-specific destructive database maintenance into this application.
- Keep the existing local SigmaRail services untouched during migration. Hosting changes require a completed endpoint and explicit cutover plan.
- Never commit credentials, production data, or generated local user data.

## Validation

Follow `pyproject.toml` and `frontend/package.json` for checks. Prefer synthetic fixtures. Integration checks must use a dedicated test database; production ClickHouse remains read-only.
