"""Gate G0 (paper 2 v4 plan, section 3.1): every extracted scan must reproduce paper 1's registered FLAMeS row
(results/decisions.csv): PV, JC, IT presence, the pattern, and the number of components of at least 3 mm.
A scan that paper 1 counted as failed must be failed or absent here too. Usage: python gate_g0.py <out.jsonl or folder>
Exit code 0 only if every row agrees."""
import csv, json, sys
from pathlib import Path

P1 = Path(__file__).resolve().parents[3] / "P1_independent"
src = Path(sys.argv[1])
files = sorted(src.glob("*.jsonl")) if src.is_dir() else [src]
got = {}
for f in files:
    for line in open(f, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            got[r["scan"]] = r
reg = {f"{r['cohort']}_{r['person']}_v{r['visit']}": r
       for r in csv.DictReader(open(P1 / "results" / "decisions.csv", encoding="utf-8")) if r["tool"] == "FLAMeS"}
agree, bad, missing, p1_failed = 0, [], [], 0
for scan, r in reg.items():
    g = got.get(scan)
    if r["status"] != "ok":                                                   # paper 1 failure: never a negative, not compared
        p1_failed += 1
        continue
    if g is None or g["status"] != "ok":
        missing.append(scan)
        continue
    comps = g["components"]
    has = {k: int(any(k in c["regions"] for c in comps)) for k in ("PV", "JC", "IT")}
    mine = (has["PV"], has["JC"], has["IT"], int(sum(has.values()) >= 2), len(comps))
    theirs = (int(r["PV"]), int(r["JC"]), int(r["IT"]), int(r["pattern"]), int(r["components_3mm"]))
    if mine == theirs:
        agree += 1
    else:
        bad.append((scan, mine, theirs))
app_failed = [s for s, g in got.items() if g.get("status") == "ok" and g.get("app", {}).get("status") != "ok"]
print(f"registered rows {len(reg)}; failed in paper 1 {p1_failed}; agree {agree}; disagree {len(bad)}; missing or failed here {len(missing)}; "
      f"app rule failed {len(app_failed)}")
for b in bad[:20]:
    print("DISAGREE", b)
for m in missing[:20]:
    print("MISSING", m)
sys.exit(0 if not bad and not missing else 1)
