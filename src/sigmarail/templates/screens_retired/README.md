# Retired built-in screens

Version 2 bodies that don't convert to a version 3 query (ADR 0113 rule 4, #1142). Nothing reads
them: the catalog lists and serves only the version 3 queries in `../screens`. Each refusal is in
`tests/fixtures/builtin_screens_v3.json` and on #1142. Stage 4 (#1144) deletes this folder.
