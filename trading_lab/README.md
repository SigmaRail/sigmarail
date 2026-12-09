# SigmaRail Trading Lab runtime template

`trading_lab/` contains the LEAN project entry point, vendored SigmaRail Spec runtime, project configuration template, and runner scripts. The maintained five-slot `QCAlgorithm` implementation is packaged under `src/sigmarail_lab/lean/algorithm.py`.

SigmaRail Studio stages a per-run LEAN project from these sources, adds the installed SigmaRail Lab package, and injects the selected strategy ID and run settings. Generated folders are run snapshots, not source repositories. The C# LEAN engine and its Docker image remain separate.

## Python packages in the LEAN image

LEAN runs each staged project in the slim image `ghcr.io/sigmarail/lean/lean-clickhouse` (SigmaRail/Lean `DockerfileSlim`, [#180](https://github.com/SigmaRail/sigmarail/issues/180)), pinned by digest in `.github/workflows/ci.yml` and `deploy/compose.primary.yml`. Its Python is CPython 3.11 with the standard library and only these third-party packages, from the fork's [`requirements-slim.txt`](https://github.com/SigmaRail/Lean/blob/SigmaRail/master/requirements-slim.txt):

| Purpose | Packages |
|---|---|
| LEAN start-up (`AlgorithmImports`, the pandas converter) | numpy 1.26.4, pandas 2.1.4, matplotlib 3.8.4, and their dependencies: python-dateutil, pytz, tzdata, six, contourpy, cycler, fonttools, kiwisolver, packaging, pillow, pyparsing |
| The v3 runtime and the vendored Spec | pydantic 2.12.5, pydantic_core, annotated-types, typing-inspection, typing_extensions |
| pandas' optional accelerators | Bottleneck, numexpr, pyarrow |
| Also imported | cloudpickle, defusedxml |

Version 3 strategies are documents: they import nothing, and the five slots run on the code in `src/sigmarail_lab`. The list binds the runtime code and this template. An import of any other package (scipy, sklearn, statsmodels, torch and the rest of QuantConnect's research stack) fails with `ImportError` when the run starts. A package is added by adding it to `requirements-slim.txt` in the fork, publishing the image and repinning both files after the lean-smoke tests pass on it.
