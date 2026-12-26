#!/usr/bin/env python3
"""Validate shipped gettext catalogs against the GUI-only translation rule.

Checks:
- expected catalogs exist (en, de, fr, pt, pt_BR, ru, zh_CN) with valid
  headers and plural forms;
- every catalog has the same msgids as ``po/package-purger.pot``;
- ``po/en.po`` is an identity catalog;
- translated catalogs translate only GUI-owned msgids (references under
  ``package_purger/gui/`` or shared ``package_purger/text.py``), translate
  every GUI-owned msgid, and leave CLI-only msgids empty so they fall back to
  English;
- plural forms are complete, placeholders and leading/trailing newlines stay
  intact, and no entry is fuzzy;
- compiled ``.mo`` files match the current ``.po`` sources (when msgfmt is
  available).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POT = ROOT / "po" / "package-purger.pot"
GUI_PREFIXES = ("package_purger/gui/", "package_purger/text.py")

EXPECTED_CATALOGS = {
    "en": {
        "language": "en",
        "plural": "nplurals=2; plural=(n != 1);",
    },
    "de": {
        "language": "de",
        "plural": "nplurals=2; plural=(n != 1);",
    },
    "fr": {
        "language": "fr",
        "plural": "nplurals=2; plural=(n > 1);",
    },
    "pt": {
        "language": "pt",
        "plural": "nplurals=2; plural=(n != 1);",
    },
    "pt_BR": {
        "language": "pt_BR",
        "plural": "nplurals=2; plural=(n != 1);",
    },
    "ru": {
        "language": "ru",
        "plural": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    },
    "zh_CN": {
        "language": "zh_CN",
        "plural": "nplurals=1; plural=0;",
    },
}

_PLACEHOLDER_RE = re.compile(r"%\(([^)]+)\)")


def _unquote(value: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(value):
        char = value[i]
        if char == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            maps = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
            if nxt in maps:
                out.append(maps[nxt])
                i += 2
                continue
            if nxt == "u" and i + 5 < len(value):
                out.append(chr(int(value[i + 2 : i + 6], 16)))
                i += 6
                continue
            if nxt == "x":
                j = i + 2
                while j < len(value) and value[j] in "0123456789abcdefABCDEF":
                    j += 1
                out.append(chr(int(value[i + 2 : j], 16)))
                i = j
                continue
        out.append(char)
        i += 1
    return "".join(out)


def _parse_po(path: Path) -> list[dict[str, object]]:
    text = path.read_text(encoding="utf-8")
    entries: list[dict[str, object]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        refs: list[str] = []
        flags: list[str] = []
        msgid: list[str] = []
        plural: list[str] = []
        msgctxt: list[str] = []
        msgstrs: dict[int, list[str]] = {}
        cur: tuple[str, int] | None = None
        for line in block.splitlines():
            if line.startswith("#:"):
                refs.extend(line[2:].split())
            elif line.startswith("#,"):
                flags.extend(part.strip() for part in line[2:].split(","))
            elif line.startswith("msgctxt "):
                cur = ("ctx", 0)
                msgctxt = [line.split('"', 1)[1][:-1]]
            elif line.startswith("msgid_plural "):
                cur = ("id", -2)
                plural = [line.split('"', 1)[1][:-1]]
            elif line.startswith("msgid "):
                cur = ("id", -1)
                msgid = [line.split('"', 1)[1][:-1]]
            elif line.startswith("msgstr["):
                index = int(line.split("[", 1)[1].split("]", 1)[0])
                cur = ("str", index)
                msgstrs[index] = [line.split('"', 1)[1][:-1]]
            elif line.startswith("msgstr "):
                cur = ("str", 0)
                msgstrs[0] = [line.split('"', 1)[1][:-1]]
            elif line.startswith('"') and cur is not None:
                part = line[1:-1]
                kind, index = cur
                if kind == "ctx":
                    msgctxt.append(part)
                elif kind == "id":
                    if index == -1:
                        msgid.append(part)
                    elif index == -2:
                        plural.append(part)
                    else:
                        # Continuation line: belongs to the most recent field.
                        target = plural if plural else msgid
                        target.append(part)
                else:
                    msgstrs[index].append(part)
        singular = _unquote("".join(msgid))
        if not singular:
            continue
        entries.append(
            {
                "msgctxt": _unquote("".join(msgctxt)),
                "msgid": singular,
                "plural": _unquote("".join(plural)),
                "msgstr": {k: _unquote("".join(v)) for k, v in msgstrs.items()},
                "refs": refs,
                "flags": flags,
            }
        )
    return entries


def _parse_header(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    first = text.split("\n\n", 1)[0]
    lines = [line for line in first.splitlines() if line.startswith('"')]
    content = _unquote("".join(line[1:-1] for line in lines))
    fields: dict[str, str] = {}
    for line in content.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    return fields


def _gui_msgids(pot_entries: list[dict[str, object]]) -> set[str]:
    gui: set[str] = set()
    for entry in pot_entries:
        refs = entry["refs"]
        assert isinstance(refs, list)
        if any(str(ref).startswith(GUI_PREFIXES) for ref in refs):
            gui.add(str(entry["msgid"]))
    return gui


def _placeholders(text: str) -> set[str]:
    return set(_PLACEHOLDER_RE.findall(text))


def _plural_count(plural_forms: str) -> int | None:
    match = re.search(r"nplurals=(\d+)", plural_forms)
    return int(match.group(1)) if match else None


def _compare_mo(lang: str, po: Path, errors: list[str]) -> bool:
    msgfmt = shutil.which("msgfmt")
    if not msgfmt:
        return False
    committed = ROOT / "package_purger" / "locale" / lang / "LC_MESSAGES" / "package-purger.mo"
    if not committed.is_file():
        errors.append(f"{lang}: missing compiled catalog {committed.relative_to(ROOT)}")
        return True
    with tempfile.TemporaryDirectory(prefix="pp-locale-check-") as tmp:
        out = Path(tmp) / "package-purger.mo"
        result = subprocess.run(
            [msgfmt, "--check", "--output-file", str(out), str(po)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            errors.append(f"{lang}: msgfmt --check failed: {(result.stderr or result.stdout).strip()}")
            return True
        if out.read_bytes() != committed.read_bytes():
            errors.append(
                f"{lang}: compiled catalog is stale; run scripts/compile-locales.sh "
                f"({committed.relative_to(ROOT)})"
            )
    return True


def check(root: Path | None = None) -> tuple[list[str], bool]:
    global ROOT, POT
    if root is not None:
        ROOT = root
        POT = ROOT / "po" / "package-purger.pot"
    errors: list[str] = []
    if not POT.is_file():
        return [f"missing POT template: {POT}"], False
    pot_entries = _parse_po(POT)
    pot_by_id = {str(e["msgid"]): e for e in pot_entries}
    gui_ids = _gui_msgids(pot_entries)
    if not gui_ids:
        errors.append("POT has no GUI-owned msgids")
    checked_mo = False
    for lang, meta in EXPECTED_CATALOGS.items():
        po = ROOT / "po" / f"{lang}.po"
        if not po.is_file():
            errors.append(f"missing catalog: po/{lang}.po")
            continue
        header = _parse_header(po)
        if header.get("Language") != meta["language"]:
            errors.append(f"{lang}: header Language is {header.get('Language')!r}, expected {meta['language']!r}")
        if "charset=UTF-8" not in header.get("Content-Type", ""):
            errors.append(f"{lang}: header Content-Type missing charset=UTF-8")
        if header.get("Plural-Forms") != meta["plural"]:
            errors.append(f"{lang}: Plural-Forms is {header.get('Plural-Forms')!r}, expected {meta['plural']!r}")
        nplurals = _plural_count(meta["plural"]) or 1
        entries = _parse_po(po)
        by_id = {str(e["msgid"]): e for e in entries}
        missing = sorted(set(pot_by_id) - set(by_id))
        extra = sorted(set(by_id) - set(pot_by_id))
        if missing:
            errors.append(f"{lang}: {len(missing)} POT msgid(s) missing, first: {missing[0]!r}")
        if extra:
            errors.append(f"{lang}: {len(extra)} unknown msgid(s), first: {extra[0]!r}")
        for msgid, entry in by_id.items():
            if msgid not in pot_by_id:
                continue
            flags = entry["flags"]
            assert isinstance(flags, list)
            if "fuzzy" in flags:
                errors.append(f"{lang}: fuzzy entry is not allowed: {msgid!r}")
            forms = [entry["msgstr"][i] for i in sorted(entry["msgstr"])]  # type: ignore[index]
            if not isinstance(forms, list):
                forms = []
            plural_id = str(entry["plural"])
            if lang == "en":
                expected_forms = [msgid]
                if plural_id:
                    expected_forms.append(plural_id)
                if forms != expected_forms:
                    errors.append(f"en: identity catalog differs for {msgid!r}")
                continue
            if plural_id and len(forms) != nplurals:
                errors.append(f"{lang}: {msgid!r} has {len(forms)} plural form(s), expected {nplurals}")
            translated = [str(form) for form in forms if str(form)]
            if msgid not in gui_ids:
                if translated:
                    errors.append(f"{lang}: non-GUI msgid must stay untranslated: {msgid!r}")
                continue
            if not translated:
                errors.append(f"{lang}: GUI msgid is untranslated: {msgid!r}")
                continue
            if plural_id and len(translated) != len(forms):
                errors.append(f"{lang}: partially translated plural entry: {msgid!r}")
            source_placeholders = _placeholders(msgid) | _placeholders(plural_id)
            for form in translated:
                if _placeholders(form) != source_placeholders:
                    errors.append(f"{lang}: placeholder mismatch for {msgid!r}: {form!r}")
                if form.startswith("\n") != msgid.startswith("\n") or form.endswith("\n") != msgid.endswith("\n"):
                    errors.append(f"{lang}: newline mismatch for {msgid!r}")
        checked_mo = _compare_mo(lang, po, errors) or checked_mo
    return errors, checked_mo


def main() -> int:
    errors, checked_mo = check()
    if errors:
        for error in errors:
            print(f"check_locale_catalogs: {error}")
        print(f"check_locale_catalogs: {len(errors)} error(s)")
        return 1
    if not checked_mo:
        print("check_locale_catalogs: msgfmt not found; skipped .mo freshness check")
    print(f"check_locale_catalogs: ok ({len(EXPECTED_CATALOGS)} catalogs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
