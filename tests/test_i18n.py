"""Every message the code shows has its translations, with the same placeholders."""

import json
import re
import unittest

from helpers import REPO
import ata_i18n

PLACEHOLDER = re.compile(r"\{(\w+)\}")


def js_catalogs():
    """{"pt-PT": {key: text}, "pt-BR": {...}} from web/i18n.js (plain "key": "text" lines)."""
    out, lang = {}, None
    for line in (REPO / "web/i18n.js").read_text().splitlines():
        m = re.match(r'\s*"(pt-PT|pt-BR)": \{\s*$', line)
        if m:
            lang = m.group(1)
            out[lang] = {}
            continue
        m = re.match(r'\s*("(?:[^"\\]|\\.)*"): ("(?:[^"\\]|\\.)*"),?\s*$', line)
        if lang and m:
            out[lang][json.loads(m.group(1))] = json.loads(m.group(2))
    return out


class Python(unittest.TestCase):
    def test_placeholders_match(self):
        for key, (pt, br) in ata_i18n.CATALOG.items():
            want = set(PLACEHOLDER.findall(key))
            for text in (pt, br):
                if text is not None:
                    self.assertEqual(set(PLACEHOLDER.findall(text)), want, key)

    def test_every_tr_call_is_translated(self):
        sources = [REPO / "bin/ata", *(REPO / "bin").glob("ata_*.py")]
        missing = set()
        for path in sources:
            # adjacent literals are one string: "a " "b" → "a b"
            code = re.sub(r'"\s*\n\s*"', "", path.read_text())
            for m in re.finditer(r'\btrn?\(\s*"((?:[^"\\]|\\.)*)"(?:\s*,\s*"((?:[^"\\]|\\.)*)")?', code):
                for msg in m.groups():
                    if msg and json.loads(f'"{msg}"') not in ata_i18n.CATALOG:
                        missing.add(f"{path.name}: {msg}")
        self.assertEqual(sorted(missing), [])

    def test_normalize(self):
        self.assertEqual(ata_i18n.normalize("pt_PT"), "pt-PT")
        self.assertEqual(ata_i18n.normalize("pt"), "pt-BR")
        self.assertEqual(ata_i18n.normalize("pt-BR"), "pt-BR")
        self.assertEqual(ata_i18n.normalize("de-DE"), "en")
        self.assertEqual(ata_i18n.normalize(""), "")


class Web(unittest.TestCase):
    def test_every_T_call_is_translated(self):
        catalog = js_catalogs()["pt-PT"]
        app = (REPO / "web/app.js").read_text() + (REPO / "web/index.html").read_text()
        keys = set(re.findall(r'\bTn?\(\s*(?:[\w.]+,\s*)?"((?:[^"\\]|\\.)*)"', app))
        keys |= set(re.findall(r'\bTn\([^,]+,\s*"[^"]*",\s*"((?:[^"\\]|\\.)*)"', app))
        keys |= set(re.findall(r'data-i18n(?:-\w+)?="([^"]+)"', app))
        missing = sorted(k for k in (json.loads(f'"{k}"') if "\\" in k else k for k in keys) if k not in catalog)
        self.assertEqual(missing, [])

    def test_placeholders_match(self):
        for lang, catalog in js_catalogs().items():
            for key, text in catalog.items():
                self.assertEqual(set(PLACEHOLDER.findall(text)), set(PLACEHOLDER.findall(key.split("@")[0])),
                                 f"{lang}: {key}")
