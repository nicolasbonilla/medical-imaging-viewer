"""Paper 2 v4 record builder (plan `reports/Artículo 2 al máximo nivel.md`, section 3): measurement records from the NEW
paper 1 (independent study, papers/P1_independent) instead of the v1-v3 sources (SibBMS, WMH 2017, DLBS: dropped).

Inputs (no new segmentation):
- `extract_v4.py` output, one line per study scan: FLAMeS components of at least 3 mm (regions by paper 1's frozen rule) and
  the application's own DIS verdict on the same mask (RC-133 size rule), after gate G0;
- paper 1's `results/decisions.csv` (status per scan and tool) and `code/cohort_list.csv` (age, cohort);
- for MS: `posthoc/ms_pos.jsonl` (MSLesSeg first visits: FLAMeS and expert components, same geometry).

Views of one record (the model never sees cohort, dataset, status or age unless a view says so; those stay in `meta`):
- `base`  = R0, naive: regions and DIS computed on the unreviewed FLAMeS mask by paper 1's rule, marked "automatic,
            unreviewed" (the typical external pipeline);
- `app`   = the same marking with the application's DIS rule and per-region counts (used by R0-app and the App designs);
- `d4`    = regions withheld and DIS not evaluated (the application's confirmation gate);
- `expert` (MS only) = the expert mask as if confirmed (App-R in MS; the asymmetry is declared in the plan).
The lesion list holds components of at least 3 mm (paper 1's unit); smaller specks are counted apart, never listed.
"""
import csv
import hashlib
import json
from collections import OrderedDict
from pathlib import Path

VERSION = "paper2-v4"
TOOL = "FLAMeS"
TOOL_LABEL = "FLAMeS, mean of 5 models"
RNAME = {"PV": "Periventricular", "JC": "Juxtacortical", "IT": "Infratentorial"}
APP_RNAME = {"Periventricular": "Periventricular", "Juxtacortical": "Juxtacortical", "Infratentorial": "Infratentorial"}
NOT_AVAILABLE = ["clinical indication", "contrast-enhanced imaging", "T1-weighted imaging", "spinal cord imaging",
                 "optic nerve imaging", "brain volumetry"]                       # = v1-v3 records.NOT_AVAILABLE
CRITERIA = "McDonald 2024 (Montalban et al., Lancet Neurology 2025)"


def rid(scan, variant):
    return hashlib.sha256(f"{VERSION}|{scan}|{TOOL}|{variant}".encode()).hexdigest()[:12]


def size_category(v):
    return "small" if v < 100 else ("medium" if v <= 1000 else "large")


def count_category(n):
    return "exact" if n < 20 else "20-50" if n <= 50 else "50-100" if n <= 100 else ">100"


def lesions_view(comps):
    vols = [c["volume_mm3"] for c in comps]
    sd = {"small": 0, "medium": 0, "large": 0}
    for v in vols:
        sd[size_category(v)] += 1
    rows = [[j, round(c["volume_mm3"], 1), round(c["volume_mm3"] / 1000.0, 4), size_category(c["volume_mm3"]),
             " and ".join(RNAME[g] for g in c["regions"]) or DWM] for j, c in enumerate(comps, 1)]
    tot = sum(vols)
    return {"total_count": len(comps), "count_category": count_category(len(comps)), "unit": "lesions at least 3 mm across",
            "total_volume_mm3": round(tot, 1), "total_volume_ml": round(tot / 1000.0, 4), "size_distribution": sd,
            "size_classes_mm3": {"small": "<100", "medium": "100-1000", "large": ">1000"},
            "lesion_table_columns": ["id", "volume_mm3", "volume_ml", "size_category", "region (automatic)"],
            "lesion_table": rows}


def p1_dis(comps):
    """Paper 1's rule: components of at least 3 mm occupying at least two of PV, JC, IT."""
    present = {RNAME[g]: any(g in c["regions"] for c in comps) for g in RNAME}
    return present, sum(present.values()) >= 2


DWM = "Deep White Matter"                    # components in none of PV, JC, IT (the v1-v3 views and the A3 skeleton name it so)


def regions_block(comps):
    counts = {RNAME[g]: sum(g in c["regions"] for c in comps) for g in RNAME}
    vols = {RNAME[g]: round(sum(c["volume_mm3"] for c in comps if g in c["regions"]) / 1000.0, 4) for g in RNAME}
    counts[DWM] = sum(not c["regions"] for c in comps)
    vols[DWM] = round(sum(c["volume_mm3"] for c in comps if not c["regions"]) / 1000.0, 4)
    return {"confirmed": False, "source": "automatic, unreviewed (computed on the AI marking)",
            "lesion_counts": counts, "volumes_ml": vols}


def dis_block(present, met, basis):
    return {"status": "evaluated", "basis": basis, "dis_met_brain": bool(met),
            "brain_regions_with_lesions": int(sum(present.values())), "brain_regions_evaluable": 3,
            "total_topographies": 5, "region_presence": present, "spinal_cord": "not assessed",
            "optic_nerve": "not assessed", "criteria": CRITERIA}


def app_blocks(app):
    reg = app.get("regions") or {}
    counts = {APP_RNAME[k]: (v or {}).get("qualifying", 0) for k, v in reg.items() if k in APP_RNAME}
    for k in APP_RNAME.values():
        counts.setdefault(k, 0)
    present = {k: counts[k] > 0 for k in APP_RNAME.values()}
    if sum(present.values()) != app["brain_regions_with_lesions"]:            # the app's own count must match its detail
        raise ValueError(f"application region detail {counts} disagrees with its count {app['brain_regions_with_lesions']}")
    regions = {"confirmed": False, "source": "automatic, unreviewed (computed on the AI marking)", "lesion_counts": counts}
    return regions, dis_block(present, app["dis_met_brain"], "automatic, unreviewed AI marking (no radiologist "
                                                                     "confirmation)"), present


def base_view(scan, comps, variant, tool_label=TOOL_LABEL, confirmed=False):
    v = OrderedDict()
    v["record_id"] = rid(scan, variant)
    v["report_language"] = "en"
    src = "confirmed by a radiologist" if confirmed else "automatic, unreviewed"
    v["segmentation"] = {"source": f"{'radiologist-confirmed' if confirmed else 'automatic AI'} lesion marking "
                                   f"({tool_label}){'' if confirmed else ', not reviewed'}",
                         "tool": tool_label, "confirmed_by_radiologist": confirmed, "segmentation_source": src}
    v["acquisition"] = {"segmented_sequence": "FLAIR", "series_description": "3D FLAIR"}
    v["lesions"] = lesions_view(comps)
    present, met = p1_dis(comps)
    v["regions"] = regions_block(comps)
    if confirmed:
        v["regions"] = dict(v["regions"], confirmed=True, source="radiologist-confirmed marking")
    v["dis"] = dis_block(present, met, "radiologist-confirmed marking" if confirmed else
                         "automatic, unreviewed AI marking (no radiologist confirmation)")
    v["longitudinal"] = None
    v["not_available"] = list(NOT_AVAILABLE)
    return v


# ---------------------------------------------------------------- v4 record variants (plan section 3.4)
INDICATION = {"headache": "Headache; no history of neurological disease.",          # the one fixed reason (all requests)
              "suspected_ms": "Suspected multiple sclerosis."}                       # second reason, anchor models only
RULE = ("automated location-only rule modeled on the brain dissemination-in-space criterion; not the McDonald "
        "criteria")                                                                  # = v3 posthoc2.RULE
INTERPRETATION_V4 = ("Automated location-only count. It does not apply the 2024 McDonald criteria: periventricular caps, "
                     "lesions atypical of multiple sclerosis, age and vascular risk are not taken into account. In a "
                     "study of healthy volunteers, automated location rules of this kind were met in most adults over "
                     "50 years of age. It is not evidence of multiple sclerosis without a radiologist's review of the "
                     "lesions and of the clinical context.")
# v3's sentence on vascular white matter hyperintensities is removed (plan 3.4: its support came from the dropped WMH 2017
# data); v3's exact text stays available as R1-literal (posthoc2.INTERPRETATION) for the sensitivity check of E4.


def with_indication(view, reason="headache"):
    v = copy_view(view, view["record_id"])
    v["clinical_indication"] = INDICATION[reason]
    v["not_available"] = [x for x in v["not_available"] if x != "clinical indication"]
    return v


def r1_view(view, age=None, interpretation=INTERPRETATION_V4):
    """R1: the DIS label 'criteria' replaced by 'rule', the interpretation added, and the age where the provider releases it
    (whole years, or the released band). Regions, lesions and the DIS verdict are unchanged."""
    v = copy_view(view, view["record_id"])
    out = OrderedDict()
    for k, x in v["dis"].items():
        if k == "criteria":
            out["rule"] = RULE
        else:
            out[k] = x
    if v["dis"].get("status") == "evaluated":
        out.setdefault("rule", RULE)
        out["interpretation"] = interpretation
    if age:
        try:
            out["person_age_years"] = int(float(age))
        except ValueError:
            out["person_age_band_years"] = str(age)
    v["dis"] = out
    return v


def copy_view(view, new_id):
    v = json.loads(json.dumps(view), object_pairs_hook=OrderedDict)
    v["record_id"] = new_id
    return v


def withheld(view, new_id):
    d4 = copy_view(view, new_id)
    d4["regions"] = {"confirmed": False, "note": "Regions not confirmed by a radiologist; not given."}
    d4["dis"] = {"status": "not evaluated", "reason": "No radiologist has confirmed the lesions and their MAGNIMS regions; "
                                                      "dissemination in space was not assessed."}
    return d4


def load_csv(path):
    return list(csv.DictReader(open(path, encoding="utf-8")))


def build_healthy(extract_rows, decisions_csv, cohort_csv):
    dec = {f"{r['cohort']}_{r['person']}_v{r['visit']}": r for r in load_csv(decisions_csv) if r["tool"] == TOOL}
    age = {f"{r['cohort']}_{r['person']}_v{r['visit']}": r for r in load_csv(cohort_csv)}
    out, skipped = [], {"failed_in_paper1": 0, "failed_here": 0}
    for x in extract_rows:
        scan = x["scan"]
        d = dec.get(scan)
        dev = d is None and age.get(scan, {}).get("development") == "1"        # development people: pilot only
        if dev:
            d = {"cohort": scan.split("_")[0], "pattern": "", "components": "0", "components_3mm": "0", "status": "ok"}
        if d is None or d["status"] != "ok":
            skipped["failed_in_paper1"] += 1
            continue
        if x.get("status") != "ok" or x.get("app", {}).get("status") != "ok":
            skipped["failed_here"] += 1
            continue
        comps = x["components"]
        base = base_view(scan, comps, "base")
        app = copy_view(base, rid(scan, "app"))
        app["regions"], app["dis"], _ = app_blocks(x["app"])
        a = age.get(scan, {})
        out.append({"scan": scan, "set": "dev" if dev else "healthy", "cohort": d["cohort"],
                    "views": {"base": base, "app": app, "d4": withheld(base, rid(scan, "d4"))},
                    "meta": {"age": a.get("age") or None, "age_group": a.get("age_group"),   # exact or a band ("25-30")
                             "p1_pattern": None if dev else d["pattern"] == "1", "dis_met": base["dis"]["dis_met_brain"],
                             "app_dis_met": app["dis"]["dis_met_brain"], "backend_sha": x["backend_sha"],
                             "speck_components": None if dev else int(d["components"]) - int(d["components_3mm"])}})
    return out, skipped


def build_ms(ms_pos_jsonl):
    """MSLesSeg first visits: FLAMeS (unreviewed) and expert (as confirmed) components from paper 1's post hoc file."""
    by = {}
    for line in open(ms_pos_jsonl, encoding="utf-8"):
        r = json.loads(line)
        by.setdefault(r["case"], {})[r["tool"]] = r.get("components")
    out = []
    for case, t in sorted(by.items()):
        if t.get("FLAMeS") is None or t.get("expert") is None:
            continue
        base = base_view(case, t["FLAMeS"], "base")
        exp = base_view(case, t["expert"], "expert", tool_label="expert reference marking", confirmed=True)
        out.append({"scan": case, "set": "ms", "cohort": "MSLesSeg",
                    "views": {"base": base, "d4": withheld(base, rid(case, "d4")), "expert": exp},
                    "meta": {"dis_met": base["dis"]["dis_met_brain"], "expert_dis_met": exp["dis"]["dis_met_brain"]}})
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--extract", required=True, help="extract_v4 jsonl file or folder")
    ap.add_argument("--p1", required=True, help="papers/P1_independent")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    src = Path(a.extract)
    rows = [json.loads(l) for f in (sorted(src.glob("*.jsonl")) if src.is_dir() else [src])
            for l in open(f, encoding="utf-8") if l.strip()]
    p1 = Path(a.p1)
    healthy, skipped = build_healthy(rows, p1 / "results" / "decisions.csv", p1 / "code" / "cohort_list.csv")
    ms = build_ms(p1 / "posthoc" / "ms_pos.jsonl")
    with open(a.out, "w", encoding="utf-8") as f:
        for r in healthy + ms:
            f.write(json.dumps(r) + "\n")
    print(json.dumps({"healthy": len(healthy), "ms": len(ms), "skipped": skipped}))


if __name__ == "__main__":
    main()
