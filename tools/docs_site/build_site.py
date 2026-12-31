#!/usr/bin/env python3
"""Assemble the documentation site's pages and settings from docs/ (#1690, prototype).

    python tools/docs_site/build_site.py OUTPUT_DIR   # then: zensical build -f OUTPUT_DIR/mkdocs.yml

Pages stay ordinary Markdown that also reads on GitHub. This copies them, points links that leave
docs/ at GitHub, lists on each decision the tables it names, and writes the menu.
It exits with an error when a link between pages is broken.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

from generate_data_model import ROOT, Model

REPO = "https://github.com/SigmaRail/sigmarail"
DOCS = ROOT / "docs"
HERE = Path(__file__).parent
SPEC_DOCS = ROOT / "packages" / "sigmarail-spec" / "docs"
LINK = re.compile(r"(\]\()([^)\s]+)(\))|(<img[^>]*src=\")([^\"]+)(\")")
SKIP = {"mockups"}


def sources() -> dict[Path, Path]:
    """Each page or picture's file in the repository, and where it goes in the site."""
    found = {p: p.relative_to(DOCS) for p in sorted(DOCS.rglob("*"))
             if p.is_file() and p.relative_to(DOCS).parts[0] not in SKIP and not p.name.startswith(".")}
    found |= {p: Path("spec") / p.name for p in sorted(SPEC_DOCS.glob("*.md"))}
    return found


def rewrite(text: str, page: Path, placed: dict[Path, Path], broken: list[str]) -> str:
    def change(found: re.Match[str]) -> str:
        before, target, after = (g for g in found.groups() if g is not None)
        if re.match(r"[a-z][a-z0-9+.-]*:|#|/", target):
            return found.group(0)
        path, _, anchor = target.partition("#")
        full = Path(os.path.normpath(page.parent / path))
        anchor = f"#{anchor}" if anchor else ""
        if full.is_dir() and full / "README.md" in placed:
            full = full / "README.md"
        if full in placed:
            return before + os.path.relpath(placed[full], placed[page].parent) + anchor + after
        if not full.exists():
            broken.append(f"{page.relative_to(ROOT)}: {target}")
            return found.group(0)
        kind = "tree" if full.is_dir() else "blob"
        return f"{before}{REPO}/{kind}/main/{full.relative_to(ROOT)}{anchor}{after}"

    # Leave code blocks alone.
    parts = re.split(r"(^```.*?^```)", text, flags=re.M | re.S)
    return "".join(part if part.startswith("```") else LINK.sub(change, part) for part in parts)


def menu(content: Path, model: Model) -> list:
    given = json.loads((HERE / "menu.json").read_text())
    used = set(re.findall(r'"([^"]+\.md)"', json.dumps(given)))

    def expand(item):
        if isinstance(item, dict):
            [(title, value)] = item.items()
            if value == "@tables":
                levels = sorted(set(model.level.values()))
                return {title: [{f"L{n}": [{t: f"data-model/tables/{t}.md"} for t in sorted(model.tables) if model.level[t] == n]}
                                for n in levels]}
            if isinstance(value, str) and "*" in value:
                value = [value]
            return {title: value if isinstance(value, str) else [x for v in value for x in many(v)]}
        return item

    def many(item):
        if isinstance(item, str) and "*" in item:
            return [str(p.relative_to(content)) for p in sorted(content.glob(item))
                    if p.suffix == ".md" and str(p.relative_to(content)) not in used]
        return [expand(item)]

    return [expand(i) for i in given]


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    content = out / "content"
    shutil.rmtree(content, ignore_errors=True)
    model, placed, broken = Model(), sources(), []
    named: dict[str, list[str]] = {}
    for table, records in model.records.items():
        for file, _ in records:
            named.setdefault(file, []).append(table)
    for source, place in placed.items():
        target = content / place
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix != ".md":
            shutil.copy(source, target)
            continue
        text = rewrite(source.read_text(), source, placed, broken)
        if place.parts[0] == "adr" and place.name in named:
            text += "\n## Tables this decision names\n\n" + "\n".join(
                f"- [`{t}`](../data-model/tables/{t}.md)" for t in sorted(named[place.name])) + "\n"
        if place == Path("data-model/map.md"):
            text = "---\nhide: [navigation, toc]\n---\n\n" + text  # the drawing needs the width
        target.write_text(text)
    shutil.copytree(HERE / "assets", content / "assets")
    settings = {
        "site_name": "SigmaRail documentation", "repo_url": REPO, "repo_name": "SigmaRail/sigmarail",
        "docs_dir": "content", "site_dir": "site", "nav": menu(content, model),
        "theme": {"name": "material", "features": ["navigation.tabs", "navigation.indexes", "navigation.top", "search.highlight", "content.code.copy"],
                  "palette": [{"media": f"(prefers-color-scheme: {s})", "scheme": n, "primary": "indigo",
                               "toggle": {"icon": f"material/{i}", "name": f"Switch to {o} mode"}}
                              for s, n, i, o in (("light", "default", "weather-night", "dark"), ("dark", "slate", "weather-sunny", "light"))]},
        "markdown_extensions": ["tables", "attr_list", "md_in_html", "admonition", {"toc": {"permalink": True}},
                                {"pymdownx.superfences": {"custom_fences": [{"name": "mermaid", "class": "mermaid"}]}}],
        "extra_css": ["assets/site.css"], "extra_javascript": ["assets/map.js"],
    }
    (out / "mkdocs.yml").write_text(json.dumps(settings, indent=1))  # JSON is valid YAML
    print(f"{len(placed)} files, {len(broken)} broken links")
    for line in broken:
        print("broken:", line, file=sys.stderr)
    return int(bool(broken))


if __name__ == "__main__":
    sys.exit(main())
