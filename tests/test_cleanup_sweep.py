"""Runs the cleanup fixtures through the configured model in Ollama (skipped if it isn't running)."""

import importlib.util
import json
import urllib.request

import pytest

from conftest import ROOT
from openflow.cleanup import Cleaner, Target
from openflow.config import Cleanup
from openflow.dictionary import Dictionary

CFG = Cleanup()


def ollama_has_model() -> bool:
    try:
        with urllib.request.urlopen(CFG.host + "/api/tags", timeout=2) as r:
            return any(m["name"] == CFG.model for m in json.loads(r.read())["models"])
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not ollama_has_model(), reason="Ollama or the cleanup model is not available")


def test_sweep():
    spec = importlib.util.spec_from_file_location("bench", ROOT / "scripts/bench_cleanup.py")
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    c = Cleaner(CFG.model, style=CFG.style, timeout=30, min_words=0)
    failures = []
    for case in bench.load_cases():
        c.dictionary = Dictionary([(t, set()) for t in case.get("dictionary", [])])
        res = c.clean(case["raw"], Target(case.get("exe", ""), case.get("title", "")))
        problems = bench.check(case, res.text)
        if problems:
            failures.append((case["id"], problems, res.text))
    assert len(failures) <= 2, failures
