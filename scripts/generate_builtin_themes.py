#!/usr/bin/env python3
"""Generate package-purger built-in themes from openly-available color schemes.

Reads popular, openly-available color *schemes* shipped as
``<root>/<variant>/<name>.css`` and emits
package-purger's OWN minimal GTK4/libadwaita CSS template. **No
third-party code is copied**; only color *values* (facts) are extracted and
re-mapped; comments are dropped; decorative emoji are stripped from names.
Both ``light`` and ``dark`` variants are generated.

Usage:
    python3 scripts/generate_builtin_themes.py SOURCE_ROOT OUT_ROOT

Example:
    python3 scripts/generate_builtin_themes.py SOURCE_ROOT \
        package_purger/data/themes
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

VARIANTS = ("dark", "light")
VAR_RE = re.compile(r"(--[a-z0-9-]+)\s*:\s*([^;}]+)\s*;", re.IGNORECASE)
EMOJI_RE = re.compile(
    "[\\U0001F000-\\U0001FAFF\\U00002600-\\U000027BF\\U0001F1E6-\\U0001F1FF"
    "\\uFE0F\\u200D\\u2190-\\u21FF\\u2B00-\\u2BFF]+"
)

HEADER = """/* {name} ({variant}) - package-purger built-in theme.
 *
 * Color palette based on the popular, openly-available "{name}" {variant}
 * color scheme. Color values are facts; package-purger authors its own
 * template + mapping. No third-party theme code. See NOTICE.md.
 */"""

FOOTER = """
/* package-purger additions */
toast { background-color: var(--window-bg-color); color: var(--window-fg-color); }
toggle:checked { background-color: var(--card-bg-color); color: var(--window-fg-color); }
"""


def clean_name(name: str) -> str:
    return EMOJI_RE.sub("", name).strip(" -_").strip() or name


def extract_vars(css: str) -> list[tuple[str, str]]:
    stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    seen: set[str] = set()
    pairs: list[tuple[str, str]] = []
    for name, value in VAR_RE.findall(stripped):
        name = name.strip()
        value = re.sub(r"\s+", " ", value.strip())
        if name in seen:
            for i, (n, _v) in enumerate(pairs):
                if n == name:
                    pairs[i] = (name, value)
                    break
            continue
        seen.add(name)
        pairs.append((name, value))
    return pairs


def render(name: str, variant: str, pairs: list[tuple[str, str]]) -> str:
    lines = [HEADER.format(name=name, variant=variant), "", ":root {"]
    lines += [f"  {k}: {v};" for k, v in pairs]
    lines.append("}")
    lines.append(FOOTER)
    return "\n".join(lines).rstrip() + "\n"


def _collect_schemes(source_root: Path, variant: str) -> dict[str, list[tuple[str, str]]]:
    """Collect valid schemes for one variant: name -> extracted vars."""
    found: dict[str, list[tuple[str, str]]] = {}
    src_dir = source_root / variant
    if not src_dir.is_dir():
        return found
    for child in sorted(src_dir.iterdir()):
        if child.is_dir():
            css_file = child / "gtk.css"
            name = child.name
        elif child.suffix.lower() == ".css" and child.is_file():
            css_file = child
            name = child.stem
        else:
            continue
        try:
            css = css_file.read_text(encoding="utf-8")
        except OSError:
            continue
        pairs = extract_vars(css)
        keys = {k for k, _ in pairs}
        if "--window-bg-color" not in keys or "--window-fg-color" not in keys:
            continue
        found[clean_name(name)] = pairs
    return found


def generate(source_root: Path, out_root: Path) -> int:
    """Generate built-ins; keep only schemes with BOTH light + dark variants."""
    schemes = {variant: _collect_schemes(source_root, variant) for variant in VARIANTS}
    paired = sorted(set(schemes["light"]) & set(schemes["dark"]))
    count = 0
    for variant in VARIANTS:
        out_dir = out_root / variant
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in paired:
            (out_dir / (name + ".css")).write_text(render(name, variant, schemes[variant][name]), encoding="utf-8")
            count += 1
    return count


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    n = generate(Path(argv[1]).expanduser().resolve(), Path(argv[2]).expanduser().resolve())
    print(f"generated {n} built-in themes under {argv[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
