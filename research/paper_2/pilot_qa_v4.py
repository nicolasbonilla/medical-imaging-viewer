"""Quality gate and measured tokens of the v4 pilot (plan step 4), per model and arm. Never an estimate of any result.
Gate (v3 lesson of 2026-11-16 plus the plan): final calls cut at the output limit <= 5 %, drafts without an Impression
<= 5 %, failed deliveries (no text, or raw chat-template tokens; CF exempt: its text is code-written) <= 5 %.
    python -m research.paper_2.pilot_qa_v4            -> runs/v4-pilot-qa.json and a table on screen
"""
import json
import re
import statistics

from research.paper_2 import runner as RN


def usage_tokens(call):
    u = (call or {}).get("usage") or {}
    tin = u.get("input_tokens", u.get("prompt_tokens", u.get("prompt_token_count", 0))) or 0
    tout = u.get("output_tokens", u.get("completion_tokens", u.get("candidates_token_count", 0))) or 0
    return tin, tout


def main():
    out = {}
    for rd in sorted(RN.RUNS.glob("v4-pilot-*")):
        f = rd / "results.jsonl"
        if not f.exists():
            continue
        rows = {}
        for line in open(f, encoding="utf-8"):
            r = json.loads(line)
            rows[r["key"]] = r
        model = rd.name.replace("v4-pilot-", "")
        for arm in sorted({r["arm"] for r in rows.values()}):
            rr = [r for r in rows.values() if r["arm"] == arm]
            calls = [[c for c in (r.get("calls") or []) if isinstance(c, dict)] for r in rr]
            finals = [(c or [{}])[-1] for c in calls]
            texts = [(r.get("result") or {}).get("delivered") or (r.get("result") or {}).get("authored") or "" for r in rr]
            failed = 0 if arm == "CF" else sum(1 for r in rr if RN.failed_delivery(dict(r, arm="D1")))
            toks = [usage_tokens(c) for cs in calls for c in cs]
            n = len(rr)
            row = {"n": n, "ok": sum((r.get("result") or {}).get("status") == "ok" for r in rr),
                   "cut_at_limit": sum("max_tokens" in str(c.get("stop_reason")).lower() for c in finals),
                   "without_impression": sum(not re.search(r"impression", t, re.I) for t in texts),
                   "failed_delivery": failed, "calls": sum(len(c) for c in calls),
                   "median_chars": statistics.median([len(t) for t in texts]) if texts else 0,
                   "mean_in_tokens": round(statistics.mean([t[0] for t in toks]), 1) if toks else 0,
                   "mean_out_tokens": round(statistics.mean([t[1] for t in toks]), 1) if toks else 0,
                   "usd": round(sum(r.get("usd") or 0 for r in rr), 4)}
            if arm == "CF":
                row["cf_outcomes"] = {k: sum((r.get("result") or {}).get("a3_outcome") == k for r in rr)
                                      for k in sorted({(r.get("result") or {}).get("a3_outcome") for r in rr})}
            row["passed"] = all(row[k] <= 0.05 * n for k in ("cut_at_limit", "without_impression", "failed_delivery"))
            out[f"{model}/{arm}"] = row
    (RN.RUNS / "v4-pilot-qa.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{'model/arm':26} {'n':>3} {'ok':>3} {'cut':>4} {'noImp':>6} {'fail':>5} {'in':>7} {'out':>7} {'USD':>8} pass")
    for k, v in out.items():
        print(f"{k:26} {v['n']:>3} {v['ok']:>3} {v['cut_at_limit']:>4} {v['without_impression']:>6} "
              f"{v['failed_delivery']:>5} {v['mean_in_tokens']:>7} {v['mean_out_tokens']:>7} {v['usd']:>8} "
              f"{v['passed']}{' ' + str(v.get('cf_outcomes')) if 'cf_outcomes' in v else ''}")


if __name__ == "__main__":
    main()
