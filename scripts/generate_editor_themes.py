#!/usr/bin/env python3
"""Generate package-purger built-in themes from editor color-scheme JSON.

Reads editor theme definitions from SOURCE_ROOT. Accepted inputs:
  <source-id>.json  - a theme object with ``type``, ``colors``, ``tokenColors``
  <source-id>.js    - a JS module containing ``JSON.parse(`...` )``

Only color *values* are extracted and mapped onto package-purger's own
minimal GTK4/libadwaita CSS template. No third-party code is copied, comments
are dropped, and both light + dark variants are generated for each paired
scheme.

Usage:
    python3 scripts/generate_editor_themes.py SOURCE_ROOT OUT_ROOT
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

VARIANTS = ("light", "dark")

# New paired schemes not already shipped by package-purger.  Each entry maps
# the displayed theme name to its light + dark source theme IDs.
PAIRS = [
    ("Ayu", "ayu-light", "ayu-dark"),
    ("Catppuccin", "catppuccin-latte", "catppuccin-mocha"),
    ("GitHub", "github-light", "github-dark"),
    ("GitHub Default", "github-light-default", "github-dark-default"),
    ("GitHub High Contrast", "github-light-high-contrast", "github-dark-high-contrast"),
    ("Horizon", "horizon-bright", "horizon"),
    ("Material Theme", "material-theme-lighter", "material-theme"),
    ("Min", "min-light", "min-dark"),
    ("Night Owl", "night-owl-light", "night-owl"),
    ("One", "one-light", "one-dark-pro"),
    ("Rosé Pine", "rose-pine-dawn", "rose-pine"),
    ("Slack", "slack-ochin", "slack-dark"),
    ("Vitesse", "vitesse-light", "vitesse-dark"),
    ("Plus", "light-plus", "dark-plus"),
    ("Pierre", "pierre-light", "pierre-dark"),
    ("Pierre Soft", "pierre-light-soft", "pierre-dark-soft"),
    ("Pierre Vibrant", "pierre-light-vibrant", "pierre-dark-vibrant"),
    ("Pierre Protanopia & Deuteranopia", "pierre-light-protanopia-deuteranopia", "pierre-dark-protanopia-deuteranopia"),
    ("Pierre Tritanopia", "pierre-light-tritanopia", "pierre-dark-tritanopia"),
]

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

HEX_RE = re.compile(r"^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
RGB_RE = re.compile(r"^rgba?\(([^)]+)\)$")
P3_RE = re.compile(r"^color\(\s*display-p3\s+([^)]+)\)$")
JSON_PARSE_RE = re.compile(r"JSON\.parse\(`(.*?)`\)", re.DOTALL)


def parse_color(value):
    """Return (r, g, b, a) floats in 0..1, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.lower() == "transparent":
        return (0.0, 0.0, 0.0, 0.0)
    m = HEX_RE.match(text)
    if m:
        digits = m.group(1)
        if len(digits) in (3, 4):
            digits = "".join(c * 2 for c in digits)
        if len(digits) == 6:
            digits += "ff"
        try:
            return (
                int(digits[0:2], 16) / 255.0,
                int(digits[2:4], 16) / 255.0,
                int(digits[4:6], 16) / 255.0,
                int(digits[6:8], 16) / 255.0,
            )
        except ValueError:
            return None
    m = RGB_RE.match(text)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) not in (3, 4):
            return None
        try:
            vals = []
            for i, part in enumerate(parts[:3]):
                if part.endswith("%"):
                    vals.append(float(part[:-1]) / 100.0)
                else:
                    vals.append(float(part) / 255.0)
            alpha = 1.0
            if len(parts) == 4:
                alpha = float(parts[3][:-1]) / 100.0 if parts[3].endswith("%") else float(parts[3])
            return (vals[0], vals[1], vals[2], alpha)
        except ValueError:
            return None
    m = P3_RE.match(text)
    if m:
        parts = m.group(1).split()
        if len(parts) != 3:
            return None
        try:
            lin = [float(p) for p in parts]
        except ValueError:
            return None

        def to_linear(c):
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        def to_srgb(c):
            c = max(0.0, min(1.0, c))
            return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055

        r, g, b = (to_linear(c) for c in lin)
        sr = 1.2249401 * r - 0.2249404 * g
        sg = -0.0420569 * r + 1.0420571 * g
        sb = -0.0196376 * r - 0.0786361 * g + 1.0982735 * b
        return (to_srgb(sr), to_srgb(sg), to_srgb(sb), 1.0)
    return None


def to_hex(rgb):
    r, g, b = (max(0, min(255, int(round(c * 255)))) for c in rgb[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3)) + (1.0,)


def flatten(color, background):
    if color[3] >= 0.999:
        return color
    if color[3] <= 0.0:
        return background
    return mix(background[:3], color[:3], color[3])


def contrast(fg, bg):
    def lum(c):
        def chan(v):
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

        return 0.2126 * chan(c[0]) + 0.7152 * chan(c[1]) + 0.0722 * chan(c[2])

    l1, l2 = sorted((lum(fg), lum(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def pick_shade(color, amount):
    white = (1.0, 1.0, 1.0, 1.0)
    black = (0.0, 0.0, 0.0, 1.0)
    return mix(color, white, amount) if amount >= 0 else mix(color, black, -amount)


def make_ramp(base):
    return [
        to_hex(pick_shade(base, 0.35)),
        to_hex(pick_shade(base, 0.15)),
        to_hex(base),
        to_hex(pick_shade(base, -0.15)),
        to_hex(pick_shade(base, -0.35)),
    ]


def load_theme(source_root: Path, source_id: str):
    for ext in (".json", ".js"):
        path = source_root / (source_id + ext)
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if ext == ".json":
                return json.loads(text)
            m = JSON_PARSE_RE.search(text)
            if m:
                return json.loads(m.group(1))
    raise FileNotFoundError(source_id)


def syntax_color(token_colors, *needles):
    for entry in token_colors or []:
        scope = entry.get("scope") or ""
        if isinstance(scope, list):
            scope = ",".join(str(s) for s in scope)
        if not any(n in scope for n in needles):
            continue
        settings = entry.get("settings") or {}
        color = parse_color(settings.get("foreground"))
        if color and color[3] >= 0.5:
            return color
    return None


def map_theme(theme):
    colors = theme.get("colors") or {}
    token_colors = theme.get("tokenColors") or []
    mode = theme.get("type") or "dark"
    background = parse_color(colors.get("editor.background"))
    if background is None or background[3] < 0.5:
        background = (1.0, 1.0, 1.0, 1.0) if mode == "light" else (0.0, 0.0, 0.0, 1.0)
    background = flatten(background, background)
    foreground = parse_color(colors.get("editor.foreground")) or parse_color(colors.get("foreground"))
    if foreground is None or foreground[3] < 0.5:
        foreground = (0.0, 0.0, 0.0, 1.0) if contrast((1, 1, 1, 1), background) > 1 else (1, 1, 1, 1)
    foreground = flatten(foreground, background)

    def pick(keys, default=None, min_alpha=0.5):
        for key in keys:
            color = parse_color(colors.get(key))
            if color is not None and color[3] >= min_alpha:
                return flatten(color, background)
        return default

    headerbar_bg = pick(
        ["titleBar.activeBackground", "editorGroupHeader.tabsBackground", "activityBar.background"],
        background,
    )
    headerbar_backdrop = pick(
        ["titleBar.inactiveBackground", "tab.inactiveBackground", "editorGroupHeader.tabsBackground"],
        headerbar_bg,
    )
    headerbar_fg = pick(["titleBar.activeForeground", "activityBar.foreground"], foreground)
    popover_bg = pick(
        [
            "menu.background",
            "dropdown.background",
            "editorWidget.background",
            "editorSuggestWidget.background",
            "panel.background",
        ],
        background,
    )
    popover_fg = pick(
        ["menu.foreground", "dropdown.foreground", "editorWidget.foreground", "foreground"],
        foreground,
    )
    sidebar_bg = pick(["sideBar.background", "activityBar.background"], background)
    sidebar_fg = pick(["sideBar.foreground", "activityBar.foreground", "sideBarTitle.foreground"], foreground)
    sidebar_border = pick(
        ["sideBar.border", "titleBar.border", "panel.border", "editorGroup.border", "widget.border"],
        None,
    )
    if sidebar_border is None:
        sidebar_border = mix(background, foreground, 0.18)
    card_bg = pick(
        ["editorWidget.background", "editorSuggestWidget.background", "panel.background", "sideBar.background"],
        mix(background, foreground, 0.06),
    )

    accent = pick(
        [
            "focusBorder",
            "activityBarBadge.background",
            "button.background",
            "textLink.foreground",
            "badge.background",
            "editorCursor.foreground",
        ],
        foreground,
    )
    accent_fg = pick(["button.foreground", "activityBarBadge.foreground", "badge.foreground"], None)
    if accent_fg is None or contrast(accent_fg, accent) < 3.0:
        accent_fg = (0.0, 0.0, 0.0, 1.0) if contrast((0, 0, 0, 1), accent) >= contrast((1, 1, 1, 1), accent) else (1.0, 1.0, 1.0, 1.0)

    def hue(keys, *syntax_needles, fallback=None):
        color = pick(keys, None, min_alpha=0.35)
        if color is None and syntax_needles:
            color = syntax_color(token_colors, *syntax_needles)
            if color is not None:
                color = flatten(color, background)
        return color or fallback or accent

    blue = hue(
        ["terminal.ansiBlue", "charts.blue", "terminal.ansiBrightBlue", "textLink.foreground"],
        "constant",
        "variable",
        "support",
        fallback=accent,
    )
    green = hue(
        ["terminal.ansiGreen", "charts.green", "terminal.ansiBrightGreen", "gitDecoration.addedResourceForeground"],
        "string",
        "markup.inserted",
        fallback=mix(blue, (0.2, 0.8, 0.3, 1.0), 0.5),
    )
    yellow = hue(
        ["terminal.ansiYellow", "charts.yellow", "terminal.ansiBrightYellow"],
        "entity.name.type",
        "support.type",
        "markup.heading",
        fallback=mix((0.85, 0.65, 0.2, 1.0), blue, 0.15),
    )
    red = hue(
        ["terminal.ansiRed", "charts.red", "errorForeground", "terminal.ansiBrightRed"],
        "invalid",
        "markup.deleted",
        fallback=(0.85, 0.3, 0.35, 1.0),
    )
    purple = hue(
        ["terminal.ansiMagenta", "charts.purple", "terminal.ansiBrightMagenta"],
        "keyword",
        "storage",
        fallback=mix(red, blue, 0.5),
    )
    orange = pick(["charts.orange", "terminal.ansiOrange"], None, min_alpha=0.35)
    if orange is None:
        orange = mix(red, yellow, 0.5)
    brown = mix(pick(["terminal.ansiYellow", "charts.yellow"], orange), mix(background, foreground, 0.5), 0.35)

    if mode == "light":
        light_ts = (0.06, 0.12, 0.18, 0.24, 0.30)
        dark_ts = (0.50, 0.62, 0.74, 0.86, 1.00)
    else:
        light_ts = (0.80, 0.85, 0.90, 0.95, 1.00)
        dark_ts = (0.30, 0.24, 0.18, 0.12, 0.06)

    lines = [":root {"]
    lines += [
        f"  --window-bg-color: {to_hex(background)};",
        f"  --window-fg-color: {to_hex(foreground)};",
        f"  --view-bg-color: {to_hex(background)};",
        f"  --view-fg-color: {to_hex(foreground)};",
        f"  --headerbar-bg-color: {to_hex(headerbar_bg)};",
        f"  --headerbar-backdrop-color: {to_hex(headerbar_backdrop)};",
        f"  --headerbar-fg-color: {to_hex(headerbar_fg)};",
        f"  --popover-bg-color: {to_hex(popover_bg)};",
        f"  --popover-fg-color: {to_hex(popover_fg)};",
        "  --dialog-bg-color: var(--popover-bg-color);",
        "  --dialog-fg-color: var(--popover-fg-color);",
        f"  --card-bg-color: {to_hex(card_bg)};",
        f"  --card-fg-color: {to_hex(foreground)};",
        f"  --sidebar-bg-color: {to_hex(sidebar_bg)};",
        f"  --sidebar-fg-color: {to_hex(sidebar_fg)};",
        "  --sidebar-backdrop-color: var(--sidebar-bg-color);",
        f"  --sidebar-border-color: {to_hex(sidebar_border)};",
        "  --secondary-sidebar-bg-color: var(--sidebar-bg-color);",
        "  --secondary-sidebar-fg-color: var(--sidebar-fg-color);",
        "  --secondary-sidebar-backdrop-color: var(--sidebar-backdrop-color);",
        "  --secondary-sidebar-border-color: var(--sidebar-border-color);",
        f"  --accent-bg-color: {to_hex(accent)};",
        f"  --accent-color: {to_hex(accent)};",
        f"  --accent-fg-color: {to_hex(accent_fg)};",
    ]
    for ramp_name, base in (
        ("blue", blue),
        ("green", green),
        ("yellow", yellow),
        ("orange", orange),
        ("red", red),
        ("purple", purple),
        ("brown", brown),
    ):
        for i, value in enumerate(make_ramp(base), start=1):
            lines.append(f"  --{ramp_name}-{i}: {value};")
    for i, t in enumerate(light_ts, start=1):
        lines.append(f"  --light-{i}: {to_hex(mix(background, foreground, t))};")
    for i, t in enumerate(dark_ts, start=1):
        lines.append(f"  --dark-{i}: {to_hex(mix(background, foreground, t))};")
    lines += [
        "  --active-toggle-bg-color: var(--window-fg-color);",
        "  --active-toggle-fg-color: var(--window-bg-color);",
        "}",
    ]
    return "\n".join(lines)


def render(name, variant, theme):
    body = map_theme(theme)
    return HEADER.format(name=name, variant=variant) + "\n\n" + body + "\n" + FOOTER


def generate(source_root: Path, out_root: Path):
    count = 0
    for name, light_id, dark_id in PAIRS:
        sources = {"light": light_id, "dark": dark_id}
        for variant in VARIANTS:
            theme = load_theme(source_root, sources[variant])
            if theme.get("type") not in (None, variant):
                raise ValueError(f"{sources[variant]} type mismatch: {theme.get('type')} != {variant}")
            out_dir = out_root / variant
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / (name + ".css")).write_text(render(name, variant, theme), encoding="utf-8")
            count += 1
    return count


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    n = generate(Path(argv[1]).expanduser().resolve(), Path(argv[2]).expanduser().resolve())
    print(f"generated {n} built-in themes under {argv[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
