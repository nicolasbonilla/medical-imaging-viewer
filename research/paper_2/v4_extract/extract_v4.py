"""Paper 2 v4, step 2: per-person FLAMeS lesion components and the APPLICATION's brain DIS verdict, read from paper 1's
saved masks (gs://mstool-research-data/p1run/{main-1,pan-1}/masks/<scan>.tgz). No new segmentation, no cloud compute:
each archive is streamed into a temporary folder and deleted.

Per scan, one JSON line:
  components  FLAMeS components of at least 3 mm: regions (PV/JC/IT by paper 1's frozen rule), extent, volume, position
              along the nearest lateral ventricle and zone. Verbatim geometry of papers/P1_independent/posthoc/positions.py.
  app         the application's own rule on the same FLAMeS mask (classify_lesions_with_parcellation, then
              compute_dis_criteria with the RC-133 size rule), via papers/P1_independent/app_check/app_rule.one_tool.
  backend_sha the git commit of the application code used.

Gate G0 (run separately, gate_g0.py): paper 1's decision for FLAMeS (results/decisions.csv: PV, JC, IT, pattern,
components_3mm) must be reproduced from `components` for every scan.

Usage: python extract_v4.py <out.jsonl> [--limit N]
Run with NO application credentials (PRB-002): GOOGLE_APPLICATION_CREDENTIALS points to a missing file; the storage token
comes from the research gcloud configuration (CLOUDSDK_CONFIG) only.
"""
import csv, io, json, os, subprocess, sys, tarfile, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]                                   # medical-imaging-viewer
P1 = ROOT / "papers" / "P1_independent"
sys.path.insert(0, str(P1 / "code"))
assert not Path(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "C:/none/none.json")).exists(), "credentials present: refuse"

import numpy as np
import nibabel as nib
from scipy import ndimage
from scipy.spatial import cKDTree
from decide_person import LESION_LABEL, same_grid
from regions import TOUCHING, LATERAL_VENTRICLES, CEREBRAL_CORTEX, INFRATENTORIAL, extent_mm
sys.path.insert(0, str(ROOT / "backend"))
from app.services.ms_region_classifier import classify_lesions_with_parcellation   # the application's code, unchanged
from app.services.lesion_analysis_service import compute_dis_criteria


def one_tool(labels_img, mask_img, tool):
    """As papers/P1_independent/app_check/app_rule.one_tool (same calls, FLAIR grid), but keeps the application's
    per-region detail: app_rule read a key the application does not return ("region_presence"; the application's key
    is "region_details"), so its region counts were always empty. Its DIS verdict is unaffected."""
    if not same_grid(mask_img, labels_img):
        raise ValueError("mask not on the FLAIR grid")
    mask = np.asanyarray(mask_img.dataobj) == LESION_LABEL[tool]
    spacing = tuple(float(v) for v in np.sqrt((labels_img.affine[:3, :3] ** 2).sum(0)))
    parcellation = np.asanyarray(labels_img.dataobj).astype(np.int32)
    regions = classify_lesions_with_parcellation(mask.astype(np.uint8), parcellation, spacing)
    if regions["classified_mask"] is None:
        return {"dis_met_brain": False, "brain_regions_with_lesions": 0, "regions": {}, "lesions_classified": 0,
                "note": "no lesion component (classifier returned its empty result)"}
    dis = compute_dis_criteria(regions["classified_mask"], voxel_spacing=spacing)
    return {"dis_met_brain": bool(dis["dis_met_brain"]), "brain_regions_with_lesions": dis["brain_regions_with_lesions"],
            "regions": {k: {"qualifying": v.get("qualifying_lesion_count"), "below_size": v.get("below_size_lesion_count"),
                            "voxels": v.get("voxel_count")} for k, v in dis.get("region_details", {}).items()},
            "lesions_classified": regions["total_classified"], "dis_criteria_version": dis.get("dis_criteria_version")}

if os.environ.get("BACKEND_SHA"):                                             # on the machine: set from the bundle (git archive)
    BACKEND_SHA, BACKEND_DIRTY = os.environ["BACKEND_SHA"], False
else:
    BACKEND_SHA = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    BACKEND_DIRTY = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "backend"], capture_output=True,
                                   text=True).stdout.strip() != ""
_tok = {"t": 0, "v": ""}
LIST = None


def token():
    if time.time() - _tok["t"] > 1800:
        _tok["v"] = subprocess.run("gcloud auth print-access-token", shell=True, capture_output=True, text=True).stdout.strip()
        _tok["t"] = time.time()
    return _tok["v"]


def get(obj):
    u = "https://storage.googleapis.com/storage/v1/b/mstool-research-data/o/" + urllib.parse.quote(obj, safe="") + "?alt=media"
    for i in range(5):
        try:
            return urllib.request.urlopen(urllib.request.Request(u, headers={"Authorization": "Bearer " + token()}),
                                          timeout=180).read()
        except Exception:
            time.sleep(3 + 4 * i)
    raise IOError(obj)


def describe(mask, anatomy, affine):
    """Verbatim from papers/P1_independent/posthoc/positions.py (frozen geometry)."""
    sides = tuple(float(v) for v in np.sqrt((affine[:3, :3] ** 2).sum(0)))
    world = lambda ijk: (affine[:3, :3] @ ijk.T).T + affine[:3, 3]
    near_v = ndimage.binary_dilation(np.isin(anatomy, LATERAL_VENTRICLES), TOUCHING, 1)
    near_c = ndimage.binary_dilation(np.isin(anatomy, CEREBRAL_CORTEX), TOUCHING, 1)
    infra = np.isin(anatomy, INFRATENTORIAL)
    vent = {}
    for lab in (4, 43):
        pts = world(np.argwhere(anatomy == lab).astype(float))
        if len(pts) >= 50:
            vent[lab] = (cKDTree(pts), np.percentile(pts[:, 1], 1), np.percentile(pts[:, 1], 99))
    labelled, _ = ndimage.label(mask, TOUCHING)
    out = []
    for number, box in enumerate(ndimage.find_objects(labelled), start=1):
        inside = labelled[box] == number
        vox = np.argwhere(inside)
        ext = extent_mm(vox, sides)
        if ext < 3 - 1e-6:
            continue
        regions = []
        if infra[box][inside].mean() >= 0.5:
            regions.append("IT")
        else:
            if near_v[box][inside].any():
                regions.append("PV")
            if near_c[box][inside].any():
                regions.append("JC")
        pts = world((vox + [s.start for s in box]).astype(float))
        c = pts.mean(0)
        best = None
        for lab, (tree, y_post, y_ant) in vent.items():
            d = float(tree.query(pts[:: max(1, len(pts) // 400)])[0].min())
            if best is None or d < best[0]:
                best = (d, (c[1] - y_post) / (y_ant - y_post))
        d, t = best if best else (99.0, 0.5)
        zone = "cap" if t >= 0.85 and d <= 5 else "posterior" if t <= 0.30 and d <= 12 else "other"
        out.append({"t": round(float(t), 4), "d": round(d, 2), "extent_mm": round(float(ext), 2),
                    "volume_mm3": round(len(vox) * float(np.prod(sides)), 1), "regions": regions, "zone": zone})
    return out


def scans():
    if LIST:                                                                  # e.g. the 30 development people (pilot only)
        for obj in (l.strip() for l in open(LIST, encoding="utf-8") if l.strip()):
            yield Path(obj).name[:-len(".tgz")], obj
        return
    rows = [r for r in csv.DictReader(open(P1 / "results" / "decisions.csv", encoding="utf-8")) if r["tool"] == "FLAMeS"]
    for r in rows:
        scan = f"{r['cohort']}_{r['person']}_v{r['visit']}"
        yield scan, ("p1run/pan-1/masks/" if r["cohort"] == "PAN" else "p1run/main-1/masks/") + scan + ".tgz"


def main(out_path, limit=None, local=None, shard=(0, 1)):
    done = set()
    if Path(out_path).exists():
        done = {json.loads(l)["scan"] for l in open(out_path, encoding="utf-8") if l.strip()}
    n = 0
    for k, (scan, obj) in enumerate(scans()):
        if scan in done or k % shard[1] != shard[0]:
            continue
        if limit is not None and n >= limit:
            break
        n += 1
        row = {"scan": scan, "backend_sha": BACKEND_SHA, "backend_dirty": BACKEND_DIRTY}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                raw = (Path(local) / obj.split("p1run/")[1]).read_bytes() if local else get(obj)
                with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                    for m in t.getmembers():
                        if m.isfile() and Path(m.name).name in ("labels_on_flair.nii.gz", "flames.nii.gz"):
                            (Path(tmp) / Path(m.name).name).write_bytes(t.extractfile(m).read())
                lab = nib.load(str(Path(tmp) / "labels_on_flair.nii.gz"))
                fl = nib.load(str(Path(tmp) / "flames.nii.gz"))
                anatomy = np.asanyarray(lab.dataobj)
                row["components"] = describe(np.asanyarray(fl.dataobj) == LESION_LABEL["FLAMeS"], anatomy, lab.affine)
                try:
                    row["app"] = {"status": "ok", **one_tool(lab, fl, "FLAMeS")}
                except Exception as error:
                    row["app"] = {"status": "failed", "error": f"{type(error).__name__}: {error}"[:300]}
                row["status"] = "ok"
        except Exception as error:                                            # missing archive, failed run: kept, counted
            row.update(status="failed", error=f"{type(error).__name__}: {error}"[:300])
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        print(scan, row["status"], flush=True)


if __name__ == "__main__":
    arg = lambda k: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else None
    sh = arg("--shard")                                                       # "i/n": every n-th scan from i
    LIST = arg("--list")                                                      # file of mask-archive object paths
    main(sys.argv[1], int(arg("--limit")) if arg("--limit") else None, arg("--local"),
         tuple(int(x) for x in sh.split("/")) if sh else (0, 1))
