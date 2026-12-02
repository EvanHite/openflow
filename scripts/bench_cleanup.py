"""Runs cleanup models over tests/fixtures/cleanup.jsonl and scores them.

python scripts/bench_cleanup.py qwen3.5:2b qwen3.5:4b "hf.co/superwhisper/s1-mini-GGUF:Q4_K_M=s1"
A "=s1" suffix uses the S1-mini prompt format.
"""

import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openflow.cleanup import Cleaner, Target  # noqa: E402
from openflow.dictionary import Dictionary  # noqa: E402

DASHES = ("\u2014", "\u2013")


def load_cases(name: str = "cleanup.jsonl") -> list[dict]:
    lines = (ROOT / "tests/fixtures" / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def check(case: dict, out: str) -> list[str]:
    problems = []
    low = out.lower()
    for s in case.get("must", []):
        if s.lower() not in low:
            problems.append(f"missing {s!r}")
    for s in case.get("must_not", []):
        if s.lower() in low:
            problems.append(f"has {s!r}")
    bullets = sum(1 for line in out.splitlines() if line.lstrip().startswith(("- ", "* ", "•")) or re.match(r"\s*\d+[.)] ", line))
    if "bullets" in case and bullets != case["bullets"]:
        problems.append(f"{bullets} bullets, want {case['bullets']}")
    if case.get("single_line") and "\n" in out.strip():
        problems.append("not one line")
    if case.get("multiline") and "\n" not in out.strip():
        problems.append("no line breaks")
    if case.get("min_sentences") and len(re.findall(r"[.!?](\s|$)", out)) < case["min_sentences"]:
        problems.append("still one run-on sentence")
    if any(d in out for d in DASHES):
        problems.append("em dash")
    return problems


def run(spec: str, cases: list[dict], verbose: bool) -> None:
    model, _, style = spec.partition("=")
    print(f"\n=== {model} ({style or 'general'}) ===")
    c = Cleaner(model, style=style or "general", timeout=30, min_words=0)
    c.warm()
    time.sleep(0.2)
    c.clean("warm up this model please so timing is fair", Target())
    times, passed = [], 0
    for case in cases:
        c.dictionary = Dictionary([(t, set()) for t in case.get("dictionary", [])])
        target = Target(case.get("exe", ""), case.get("title", ""))
        res = c.clean(case["raw"], target)
        times.append(res.seconds)
        problems = check(case, res.text)
        if not res.used_model:
            problems.append(f"fallback ({res.reason})")
        passed += not problems
        mark = "ok  " if not problems else "FAIL"
        print(f"{mark} {case['id']:14s} {res.seconds * 1000:5.0f}ms {'; '.join(problems)}")
        if verbose or problems:
            for line in res.text.splitlines() or [""]:
                print(f"       | {line}")
    print(f"--> {passed}/{len(cases)} passed, median {statistics.median(times) * 1000:.0f}ms, max {max(times) * 1000:.0f}ms")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "-v" and not a.startswith("--cases=")]
    names = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--cases=")] or ["cleanup.jsonl"]
    cases = [c for n in names for c in load_cases(n)]
    for spec in args:
        run(spec, cases, "-v" in sys.argv)
