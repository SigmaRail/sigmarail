# Documentation site (prototype, #1690)

Pages are Markdown in `docs/`, and they also read on GitHub.

- `generate_data_model.py` writes `docs/data-model/` from the lineage manifest and the SQL files. `--check` fails when it is out of date.
- `build_site.py OUTPUT_DIR` assembles the pages, menu (`menu.json`) and settings, and fails on a broken link between pages.
- `purposes.json` holds each table's one-line purpose. `assets/` holds the map's drawing code and styles.

Build and view it, with OUTPUT_DIR outside the repository:

    python tools/docs_site/generate_data_model.py
    python tools/docs_site/build_site.py OUTPUT_DIR
    zensical build -f OUTPUT_DIR/mkdocs.yml
    python -m http.server 4310 --bind 127.0.0.1 --directory OUTPUT_DIR/site

Zensical 0.1.8 was used for the prototype. A page in `docs/concepts/` names its tables on a `tables: [a, b]` line at the top, and those tables then link back to it.
