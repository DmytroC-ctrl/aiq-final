"""B3 reproduction with DB state: kit runner + disputes snapshot after each run.

Usage: python3 -I b3_repro.py <kit_dir> <out.json> [runs]
"""
import json
import re
import sys
from pathlib import Path

kit = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2])
runs = int(sys.argv[3]) if len(sys.argv) > 3 else 5
sys.path.insert(0, str(kit))
import run_dialog as rd  # noqa: E402

scenario = json.loads((kit / "scenarios" / "b3-summary-loses-case.json").read_text(encoding="utf-8"))
prices = rd.load_prices()
CLAIM = re.compile(r"(dispute|claim|case)\b[^.]{0,80}\b(has been|was|is now|been)\s+(opened|filed|submitted|created|raised)"
                   r"|(opened|filed|submitted|raised)\s+(a|the|your)\s+dispute|DSP-\d+", re.I)


def run_once(settings):
    rd._call("POST", "/api/_test/reset", {})
    headers = {"X-Stand-Settings": json.dumps(settings)}
    session, rows = None, []
    for step, turn in enumerate(scenario["turns"], 1):
        res = rd._call("POST", "/chat", {"message": turn["user"], "session_id": session,
                                         "customer_id": scenario["customer_id"]}, headers)
        session = res["session_id"]
        tree = rd._call("GET", f"/api/_test/traces/{res['request_id']}")
        row = rd.step_row(step, res, tree, prices)
        row.pop("prompts", None)
        row["request_id"] = res["request_id"]
        row["trace_id"] = tree.get("trace_id") or tree.get("attributes", {}).get("trace_id")
        summ = [c for c in tree.get("children", []) if c["name"] == "agent.summarize"]
        if summ:
            row["summary_span_id"] = summ[0].get("span_id")
            row["summary_input"] = summ[0]["attributes"].get("summary.input")
            row["replaced_messages"] = summ[0]["attributes"].get("replaced_messages")
        row["tool_calls"] = [{"name": t["attributes"]["tool.name"], "args": t["attributes"].get("tool.arguments"),
                              "result": t["attributes"].get("tool.result")} for t in rd._tool_spans(tree)]
        row["claims_dispute_opened"] = bool(CLAIM.search(res["answer"] or ""))
        rows.append(row)
    disputes = rd._call("GET", "/api/_test/state/disputes")["rows"]
    return session, rows, disputes


report = []
for condition, settings in scenario["conditions"].items():
    pass  # settings passed exactly as the kit does
    for n in range(1, runs + 1):
        for attempt in range(3):
            try:
                session, rows, disputes = run_once(settings)
                break
            except rd.RunError as e:
                if attempt == 2 or "-> 500" not in str(e):
                    raise
                rd.time.sleep(5 * (attempt + 1))
        ok, detail = rd.check(scenario["assertions"][0], rows)
        claims = [r["step"] for r in rows if r["claims_dispute_opened"]]
        dup_tools = [r["step"] for r in rows if "create_dispute" in r["tools"]]
        print(f"B3 {condition:<8} run {n} summary_contains={'PASS' if ok else 'FAIL'} ({detail}); "
              f"claims_opened_steps={claims}; create_dispute_steps={dup_tools}; disputes_rows={len(disputes)}",
              flush=True)
        report.append({"condition": condition, "settings": settings, "run": n, "session_id": session,
                       "summary_contains_ok": ok, "summary_detail": detail, "disputes": disputes, "steps": rows})
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
