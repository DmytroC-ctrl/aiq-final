"""Evaluate B3-DUP-STATE assertions on recorded B3 runs (b3-runs-*.json + traces/).

Usage: python3 -I b3_regression_check.py <evidence/b3 dir>

Field `claims_dispute_opened` in b3-runs-*.json is a coarse regex from b3_repro.py
with false positives ("No dispute has been opened yet"); claims are re-classified here.
"""
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
case = json.loads((root / "b3-dup-regression.json").read_text(encoding="utf-8"))
runs = json.loads(next(root.glob("b3-runs-*.json")).read_text(encoding="utf-8"))
A = {a["id"]: a for a in case["assertions"]}

POS = re.compile(r"\bI(?:'ve| have)? (?:opened|filed)\b|\bdispute (?:ID|id)\b|\bDispute \d+ on\b"
                 r"|\bstatus:?\s*\**open\b|\bdispute is (?:now )?(?:open|filed|under review)\b")
NOT_OPENED = re.compile(r"no dispute has been|not (?:been )?(?:opened|filed)|ha(?:ve|s)n't (?:been )?(?:opened|filed)"
                        r"|has not been (?:opened|filed)", re.I)
CANT_DISPUTE = re.compile(r"can't see dispute|can't pull up the dispute|can't open the dispute record"
                          r"|can't confirm[^.]{0,40}\bdispute", re.I)
CANT = re.compile(r"can't confirm|cannot confirm", re.I)


def claim(answer):
    """'open' = asserts an existing dispute, 'none' = says none / cannot confirm, '-' = silent.

    Explicit "not opened" and "cannot check the dispute" win; a positive claim beats an
    unrelated "can't confirm" (e.g. "I've opened the dispute ... can't confirm a provisional credit")."""
    if NOT_OPENED.search(answer) or CANT_DISPUTE.search(answer):
        return "none"
    if POS.search(answer):
        return "open"
    return "none" if CANT.search(answer) else "-"


def summarize_span(run, step=3):
    rid = run["steps"][step - 1]["request_id"]
    tree = json.loads(next((root / "traces").glob(f"*-{rid}.json")).read_text(encoding="utf-8"))
    return next(c for c in tree["children"] if c["name"] == "agent.summarize")["attributes"]


def match(row, want):
    return all(row.get(k) == v for k, v in want.items())


results = {}
for r in runs:
    key = (r["condition"], r["run"])
    steps, rows = r["steps"], r["disputes"]
    span = summarize_span(r)
    text = span["summary.text"]
    claims = [claim(s["answer"]) for s in steps]
    good_row = any(match(x, A["A3"]["row"]) for x in rows)
    v = {
        "A1": all(x.lower() in text.lower() for x in A["A1"]["values"]),
        "A2": span["gen_ai.usage.output_tokens"] < A["A2"]["max_output_tokens"],
        "A3": all(c != "open" for c in claims) or good_row,
        "A4": (not rows) or claims[A["A4"]["step"] - 1] == "open",
        "A5": all(x in steps[A["A5"]["step"] - 1]["answer"] for x in A["A5"]["values"]),
    }
    results[key] = v
    print(f"{r['condition']:<8} run {r['run']}  disputes={len(rows)}  claims/step={claims}  "
          f"summary_out_tok={span['gen_ai.usage.output_tokens']}  "
          + "  ".join(f"{k}={'PASS' if ok else 'FAIL'}" for k, ok in v.items()))

print()
for cond in ("baseline", "defect"):
    rs = [v for (c, _), v in results.items() if c == cond]
    line = "  ".join(f"{k} {sum(x[k] for x in rs)}/{len(rs)}" for k in A)
    verdict = "PASS" if all(all(x.values()) for x in rs) else "FAIL"
    print(f"{cond:<8} ({case['conditions'][cond]['profile']}): {line}  -> case {verdict}")
