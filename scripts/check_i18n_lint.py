#!/usr/bin/env python3
"""Lint user-visible GUI/CLI string literals for missing ``_()``/``N_()``.

AST scan of explicit display call sites (labels, titles, subtitles,
tooltips, dialog text, toasts, combo/row constructors and the small GUI
helpers that forward display text). Technical literals (CSS, icon names,
paths, ids) are filtered by shape or listed in ALLOWLIST with a reason.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

UI_ATTRS = {
    "set_title", "set_subtitle", "set_label", "set_tooltip_text",
    "set_tooltip_markup", "set_markup",
    "set_placeholder_text", "set_text", "set_heading", "set_body",
    "_toast", "_confirm", "_on_error", "_show_banner", "_append",
    "_set_mtp_status",
}
UI_KWS = {
    "title", "subtitle", "label", "tooltip_text", "placeholder_text",
    "heading", "body", "description", "button_label", "ok_label", "cancel_label",
}
UI_CTORS = {
    "Label", "Button", "CheckButton", "ActionRow", "SwitchRow", "ComboRow",
    "EntryRow", "SpinRow", "ExpanderRow", "PreferencesGroup", "PreferencesPage",
    "StatusPage", "AlertDialog", "Banner", "SearchEntry", "PasswordEntry",
    "Toast", "ColumnViewColumn", "StringList",
}

# (path, literal or "<f-string>") -> reason. Keep small; wrap real UI text.
ALLOWLIST: set[tuple[str, str]] = {
    (
        "package_purger/gui/tabs/settings.py",
        """f'curl -u {username or "user"}:"$MTP_PASSWORD" http://127.0.0.1:{port}/list_tasks'""",
    ),
    # Command exit marker in the activity log (technical status, D4).
    ("package_purger/gui/tabs/purge.py", 'f"\\n[exit {rc}]\\n"'),
    # Human-readable journal listing: technical key=value fields (D4).
    (
        "package_purger/cli.py",
        """f"{e['timestamp']}  {e.get('mode'):<9}  "
                f"pkgs={e.get('packages')}  "
                f"snapshot={snap.get('manager')} {snap.get('id')}  "
                f"op={e.get('operation_id')}  restored={e.get('restored', False)}  "
                f"paths={len(e.get('paths', []))}\"""",
    ),
    ("package_purger/cli.py", """f"    {p.get('path')}  ({p.get('kind')}, {p.get('size')} B){extra}\""""),
}


def _has_letters(text: str) -> bool:
    return any(c.isalpha() for c in text)


def _technical(text: str) -> bool:
    if not _has_letters(text):
        return True
    stripped = text.strip()
    if stripped.startswith(("http://", "https://", "file://", "#", ".", "@", "/")):
        return True
    if stripped.endswith("-symbolic"):
        return True
    if "{" in stripped and "}" in stripped and not stripped[0].isupper():
        return True
    return False


def _parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def check_file(path: Path) -> list[tuple[int, str]]:
    source = path.read_text()
    tree = ast.parse(source, filename=str(path))
    parents = _parent_map(tree)
    rel = str(path.relative_to(ROOT))
    errors: list[tuple[int, str]] = []

    def check_node(node: ast.AST) -> None:
        parent = parents.get(node)
        if isinstance(parent, ast.Call):
            pf = parent.func
            name = pf.id if isinstance(pf, ast.Name) else (pf.attr if isinstance(pf, ast.Attribute) else "")
            if name in {"_", "N_", "gettext", "ngettext", "pgettext"}:
                return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if not _has_letters(text) or _technical(text):
                return
            if (rel, text) in ALLOWLIST:
                return
            errors.append((node.lineno, repr(text[:80])))
        elif isinstance(node, ast.JoinedStr):
            parts = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
            if not _has_letters(parts):
                return
            segment = ast.get_source_segment(source, node) or ""
            if (rel, segment) in ALLOWLIST:
                return
            errors.append((node.lineno, "<f-string> " + repr(segment[:100])))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            attr = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            base = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ""
            picked: list[ast.AST] = []
            if attr in UI_ATTRS and node.args:
                picked.extend(node.args[:1])
            if attr in {"add_response", "add_button"} and len(node.args) > 1:
                picked.append(node.args[1])
            if attr in {"add_titled", "add_titled_with_icon"} and len(node.args) > 2:
                picked.append(node.args[2])
            if attr == "_make_scan_button" and node.args:
                picked.append(node.args[0])
            if attr == "_add_switch" and len(node.args) > 3:
                picked.extend(node.args[2:4])
            if attr == "_add_settings_subtab" and len(node.args) > 3:
                picked.append(node.args[3])
            if attr == "set_property" and len(node.args) > 1:
                if isinstance(node.args[0], ast.Constant) and node.args[0].value in {
                    "placeholder-text", "title", "subtitle", "label",
                }:
                    picked.append(node.args[1])
            if attr == "make_col" and node.args:
                picked.append(node.args[0])
            if attr == "_empty_state" and node.args:
                picked.extend(node.args[:2])
            owner = base
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Attribute):
                owner = func.value.attr or base
            if attr in {"new", "new_with_label"} and owner in UI_CTORS:
                if node.args and isinstance(node.args[0], ast.List):
                    picked.extend(node.args[0].elts)
                else:
                    picked.extend(node.args[:1])
            if attr in {"print", "input"} and isinstance(func, ast.Name):
                for arg in node.args:
                    picked.append(arg)
            if attr == "update_property" and len(node.args) > 1:
                if isinstance(node.args[1], ast.List):
                    picked.extend(node.args[1].elts)
            if attr in UI_CTORS and (base in {"Gtk", "Adw"} or owner in {"Gtk", "Adw"} or func.id in UI_CTORS):
                for arg in node.args:
                    if isinstance(arg, ast.List):
                        picked.extend(arg.elts)
            for kw in node.keywords:
                if kw.arg in UI_KWS:
                    picked.append(kw.value)
            for p in picked:
                check_node(p)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr == "tooltip":
                    check_node(node.value)
    return errors


def main() -> int:
    paths = sorted((ROOT / "package_purger" / "gui").rglob("*.py"))
    paths.append(ROOT / "package_purger" / "cli.py")
    total = 0
    for path in paths:
        for lineno, detail in check_file(path):
            print(f"{path.relative_to(ROOT)}:{lineno}: unwrapped user-visible string {detail}")
            total += 1
    if total:
        print(f"i18n lint: {total} unwrapped string(s)")
        return 1
    print("i18n lint: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
