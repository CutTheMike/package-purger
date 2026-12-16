# Package Purger themes

Package Purger ships built-in light + dark color schemes and can also load
external ones. **Built-ins have both light + dark variants.**

![Themes](../assets/screenshots/themes.png)

Pick a theme in **Settings → Appearance → Theme**; choose color mode
**Auto (System) / Light / Dark**.
**Custom CSS themes**: drop a custom theme in local data or config folder;
no Settings source UI needed; it appears in **Theme** options. Custom themes
may have **both variants or only one** (`light` or `dark`).
Themes are **app-only**: package-purger injects an in-memory
`Gtk.CssProvider` at `Gtk.STYLE_PROVIDER_PRIORITY_USER`. It never writes
system GTK configuration, sets `GTK_THEME`, or spawns subprocesses.

## Where themes live

A *theme root* contains `light/` and `dark/` subdirectories. Within a variant,
layouts are accepted (symlinks are followed; broken links are skipped):

- `<root>/<variant>/<name>/gtk.css` — a directory containing `gtk.css`
- `<root>/<variant>/<name>.css` — a single CSS file
- `<root>/<name>/light.css` + `<root>/<name>/dark.css` — custom theme folder
- `<root>/<name>/light/gtk.css` + `<root>/<name>/dark/gtk.css` — custom folders

Theme names are the directory name or the `.css` file stem (emoji and spaces
are allowed). Themes present in multiple roots are de-duplicated by name; the
first root wins.

Search order (first match wins):

1. `$PACKAGE_PURGER_THEMES` (colon-separated paths)
2. `theme_folder` setting (colon-separated; not shown in Settings)
3. **Local data folder** `~/.local/share/package-purger/themes`
   (`$XDG_DATA_HOME/package-purger/themes`)
4. **Config folder** `~/.config/package-purger/themes`
   (`$XDG_CONFIG_HOME/package-purger/themes`, or `PACKAGE_PURGER_CONFIG`
   parent `/themes`)
5. **Bundled built-ins** `package_purger/data/themes`
6. `<repo>/themes`

Select a theme in Settings → Appearance. `theme` holds the name;
`system` (**Auto (System)**) keeps libadwaita defaults + system accent.
`theme_mode` is `auto` / `light` / `dark`. In `auto`, package-purger follows
`Adw.StyleManager` dark/light and re-applies on `notify::dark`. (Legacy
`light_theme`/`dark_theme` keys are read for back-compat; `theme` wins.)

## Installing custom CSS themes

Custom CSS themes need **no Settings source UI**. Put a **custom** theme in a local or config folder; package-purger scans `_theme_search_paths()`
and shows it in **Settings → Appearance → Theme**. `system` remains
**Auto (System)**.

### Choose a folder

Local data folder (highest custom priority before bundled built-ins):

```text
~/.local/share/package-purger/themes
# or $XDG_DATA_HOME/package-purger/themes
```

Config folder:

```text
~/.config/package-purger/themes
# or $XDG_CONFIG_HOME/package-purger/themes
# or parent of PACKAGE_PURGER_CONFIG + /themes
```

Other roots still work: `theme_folder`, `PACKAGE_PURGER_THEMES`, `<repo>/themes`.

### Choose a layout

Built-ins are generated **paired**. Custom CSS themes may provide **only one
variant**. `_apply_theme` applies `<name>/<variant>...` for `variant` =
`light`/`dark` chosen by **Color mode**; a custom one-variant theme falls back
to its only provided variant.

```text
# option A: variant folders
<root>/light/<name>.css
<root>/dark/<name>.css

<root>/light/<name>/gtk.css
<root>/dark/<name>/gtk.css

# option B: custom theme folder
<root>/<name>/light.css
<root>/<name>/dark.css

<root>/<name>/light/gtk.css
<root>/<name>/dark/gtk.css
```

### CSS requirements

- Theme name = directory name or `.css` stem; emoji/spaces allowed but stripped
  for matching.
- No `@import`.
- No remote `url(...)` (`http`, `https`, `//`, `data:`, `file:`, `ftp:`); local
  `url(...)` allowed.
- Max 256 KiB per file.
- `--window-bg-color` + `--window-fg-color` **required** in each variant, or
  theme ignored.
- Set concrete `--view-*`, `--headerbar-*`, `--popover-*`, `--dialog-*`,
  `--card-*`, `--sidebar-*`, `--secondary-sidebar-*`, accent/status colors, and
  `--active-toggle-*` as desired. `var(...)` references are resolved by GTK.
- `_named_color_defines` emits concrete libadwaita `@define-color` named
  colors; accent fallback `--accent-bg-color` → `--accent-color` → `--blue-3`.
- App-only `Gtk.CssProvider`; no system GTK writes; no `GTK_THEME`.

### Jungle test theme

A paired custom test theme is generated at:

```text
<repo>/themes/Jungle/light.css
<repo>/themes/Jungle/dark.css
```

Jungle colors, paired light + dark, no imports, no remote URLs. Select
**Jungle** in **Theme**. To install a copy for yourself:

```sh
mkdir -p ~/.config/package-purger/themes/Jungle
cp <repo>/themes/Jungle/light.css ~/.config/package-purger/themes/Jungle/light.css
cp <repo>/themes/Jungle/dark.css  ~/.config/package-purger/themes/Jungle/dark.css
```

## Built-in schemes

Generated from popular, openly-available **color schemes**, **not**
third-party code (see `package_purger/data/themes/NOTICE.md`). package-purger
authors its own CSS template + mapping; only palette color facts; emoji
stripped. **Both light and dark variants.** Regenerate
`scripts/generate_builtin_themes.py SOURCE_ROOT OUT_ROOT` for CSS palettes or
`scripts/generate_editor_themes.py SOURCE_ROOT OUT_ROOT` for editor color
schemes.

28 dark + 28 light (56 total, only paired schemes): Adwaita, Ayu, Catppuccin,
Everforest, GitHub, GitHub Default, GitHub High Contrast, Gruvbox Hard,
Gruvbox Medium, Gruvbox Soft, Horizon, Kanagawa, Material Theme, Min,
Night Owl, Nord, One, Pierre, Pierre Protanopia & Deuteranopia, Pierre Soft,
Pierre Tritanopia, Pierre Vibrant, Plus, Rosé Pine, Slack, Solarized,
Tokyonight, Vitesse. Full list `_available_themes()` / `_theme_names()` /
Settings → Appearance. `system` (**Auto (System)**) keeps libadwaita defaults.

## Selecting a theme

**One `theme` option.** Settings → Appearance has **Color mode**
(`theme_mode` auto/light/dark) + a single **Theme** combo (`theme`, name or
`system` / **Auto (System)**). The **light or dark variant is chosen
automatically by color mode**; in `auto`, `Adw.StyleManager` dark/light picks
the variant and re-applies on `notify::dark`. Built-ins are paired; custom
themes may provide one variant; a custom one-variant theme uses its only
variant. (Legacy
`light_theme`/`dark_theme` keys are still read for back-compat but no longer
shown; `theme` wins.)

## How color is used

package-purger styles only standard GTK4/libadwaita **named colors**. A theme
sets CSS custom properties on `:root`; libadwaita widgets read them. No app
widget hard-codes colors in Python.

### Semantic roles (surfaces + text)

| Variable | Role |
|---|---|
| `--window-bg-color` / `--window-fg-color` | main window background / text **(required)** |
| `--view-bg-color` / `--view-fg-color` | content/list background / text |
| `--headerbar-bg-color` / `--headerbar-fg-color` | title bar |
| `--headerbar-backdrop-color` / `--headerbar-border-color` | unfocused title bar / border |
| `--popover-bg-color` / `--popover-fg-color` | popovers |
| `--dialog-bg-color` / `--dialog-fg-color` | dialogs (often `var(--popover-*)`) |
| `--card-bg-color` / `--card-fg-color` | cards |
| `--sidebar-bg-color` / `--sidebar-fg-color` | sidebar |
| `--sidebar-backdrop-color` / `--sidebar-border-color` | unfocused sidebar / border |
| `--secondary-sidebar-*` | secondary sidebar (often `var(--sidebar-*)`) |

### Accent / status palettes

Each accent is a 5-step ramp `--<name>-1` … `--<name>-5` (light → dark):

- `--blue-*`, `--green-*`, `--yellow-*`, `--red-*`, `--purple-*`, `--orange-*`
- neutral ramps `--light-1..5`, `--dark-1..5`, `--brown-1..5`

Some schemes also override libadwaita status colors; otherwise Adwaita
defaults apply:

- `--destructive-bg-color`, `--destructive-color`, `--destructive-fg-color`
- `--success-*`, `--warning-*`, `--error-*`
- `--active-toggle-bg-color`, `--active-toggle-fg-color`

package-purger emits libadwaita accent named colors from concrete theme
values via `_named_color_defines`: `@define-color accent_bg_color` /
`accent_color` from concrete `--accent-bg-color`, else concrete
`--accent-color`, else concrete `--blue-3` (scheme accent ramp); `accent_fg_color`
from concrete `--accent-fg-color`. Circular `--accent-bg-color:@accent_bg_color`
is not emitted. With no concrete accent source, libadwaita's default accent
applies. package-purger can additionally override accent app-only:

- **Auto (System)** (`system`) applies system accent by **not** overriding
  libadwaita/system accent (no fallback `rgb(53,132,228)` injection; honors
  `@define-color accent_bg_color`, user `gtk.css`, or system accent); or
- **Custom accent color** (`custom_accent` + `custom_accent_color`, in the
  **Theme** group) injects `@define-color accent_bg_color` / `accent_color` /
  `accent_fg_color` + `--accent-*` at `PRIORITY_USER + 1`, **applied over the
  theme's own accent**. The color picker is left of the toggle; it stays visible but grayed-out until the toggle is on.
  The color is parsed + sanitized (`Gdk.RGBA`; emits `rgb(r,g,b)`, no injection)
  and falls back to `#3584e4`; `accent_fg_color` picks black/white by luminance.
  **Custom accent wins over system accent.**

### Values

Colors are concrete (e.g. `#RRGGBB`, `#RGB`, named, `rgba(...)`) or reference
other variables with `var(--name)`. `var()` references are resolved by GTK.

### Required + safety

A theme **must** define `--window-bg-color` and `--window-fg-color`, or it is
ignored. Theme CSS is untrusted input and is validated before use:

- no `@import`
- no remote `url(...)` (`http`, `https`, `//`, `data:`, `file:`, `ftp:`); local
  `url(...)` is allowed
- max 256 KiB
- unknown/missing theme names fall back to `system` (no crash)

Contrast of `--window-fg-color` on `--window-bg-color` is checked for a WCAG
4.5:1 ratio and surfaced as a **warning only**; it never blocks a theme.
