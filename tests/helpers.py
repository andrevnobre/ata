"""Shared setup: every test runs against a throwaway HOME and second brain.

The environment is set before bin/ata is loaded, because it reads its settings (and
~/.config/ata/env) at import time: nothing here can touch the real second brain,
the real config or the Keychain. Run with `python3 -m unittest discover tests`.
"""

import datetime as dt
import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "bin"
SANDBOX = Path(tempfile.mkdtemp(prefix="ata-tests-"))
BRAIN = SANDBOX / "second-brain"

os.environ.update({
    "HOME": str(SANDBOX / "home"),          # bin/ata reads ~/.config/ata/env from here
    "ATA_BRAIN": str(BRAIN),
    "ATA_OWNER": "Ana Lima",
    "ATA_UI_LANG": "en",
    "ATA_LLM_PROVIDER": "claude-code",
    "ATA_ATLASSIAN": "0", "ATA_SLACK": "0", "ATA_GOOGLE": "0",
})
for key in ("ATA_LLM_MODEL", "ATA_LLM_BASE_URL", "ATA_LLM_API_KEY", "ATA_CLAUDE_CONFIG_DIR"):
    os.environ.pop(key, None)
(SANDBOX / "home").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(BIN))


def _load():
    if "ata" in sys.modules:
        return sys.modules["ata"]
    loader = importlib.machinery.SourceFileLoader("ata", str(BIN / "ata"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("ata", loader))
    sys.modules["ata"] = module
    loader.exec_module(module)
    return module


ata = _load()
import ata_server  # noqa: E402

ata_server.ata = ata
WHEN = dt.datetime(2026, 12, 1, 10, 0)


class BrainTest(unittest.TestCase):
    """A fresh, empty second brain (schema 2) for each test."""

    def setUp(self):
        shutil.rmtree(BRAIN, ignore_errors=True)
        for folder in (ata.MEETINGS, ata.PEOPLE, ata.TEAMS, ata.STATE):
            folder.mkdir(parents=True, exist_ok=True)
        ata.save_json(ata.BRAIN_INFO, {"schema": ata.SCHEMA})

    def read(self, rel):
        return (BRAIN / rel).read_text()

    def write(self, rel, text):
        path = BRAIN / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def file(self, stem, summary, when=WHEN, transcript="**[00:00:01] Me:** Olá.", guests=()):
        """File a meeting as the pipeline would, from an LLM summary."""
        return ata.file_note(when, 30, summary, transcript, None, stem, f"audio/{stem}.m4a", guests)


def summary(**fields):
    """A summary as the LLM returns it, with sensible empty defaults."""
    base = {"title": "Weekly sync", "type": "team", "summary": "We talked.", "decisions": [], "actions": [],
            "topics": [], "participants": [], "people": [], "tags": []}
    base.update(fields)
    return base


for _name in ("ata", "ata_core", "ata_brain", "ata_pipeline", "ata_briefings", "ata_migrate"):
    sys.modules[_name].log = lambda msg: None  # progress lines would clutter the test output
