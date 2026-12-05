"""Paper 2 v4 pilot (plan step 4). Development people only (paper 1's 30 development scans, `set == "dev"`): never in any
estimate, never analysed as a result. Purpose: quality gate per model (stop reason, impression present, failed deliveries),
real token counts for the cost projection, and the only text from which the v4 hedge lexicon may be built.

Arms (plan 3.4) on the same record, reason for request fixed to "headache, no neurological history":
  R0   D1 (one call) on the naive view;
  R1   D1 on the corrected v4 view (rule label, interpretation, age where released);
  CF   D3 (code writes every state, the model only comments, frozen verifier) on the naive view: the generic code-first arm;
  TPL  template without any model (cost 0; written by `template_text`).
App-U, App-R and the assistant (E-C) are piloted separately with the application's pinned code (app_design machinery).

    python -m research.paper_2.pilot_v4 --records <records_v4.jsonl> --model <alias> [--n 20]
Aliases: sonnet, haiku (Anthropic, Message Batches, key completed in the process only); mistral-large, mistral-small
(Mistral API, owner's plan); llama3, teuken (Ollama on this computer, cost 0).
"""
import argparse
import json
import random
import time
from pathlib import Path

from research.agents_benchmark import config as V1
from research.agents_benchmark import providers as PV
from research.paper_2 import designs_v4 as D4
from research.paper_2 import records_v4 as R4
from research.paper_2 import runner as RN

SEED = "20261205-p2v4-pilot"
MAX_TOKENS = 2500                       # v3 lesson: reasoning models need room (Sonnet 5.5 D2 was cut at 700)
MODELS = {"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5", "mistral-large": "mistral-large-2512",
          "mistral-small": "mistral-small-2603", "llama3": "ollama:llama3:latest",
          "teuken": "ollama:teuken-7b-commercial:latest"}
# Mistral Small: docs.mistral.ai pricing to be re-read on launch day; an upper bound is used for the cap until then.
V1.PRICES.setdefault("mistral-small-2603", {"input": 0.20, "output": 0.60, "cached_input": 0.02})
CAP = {"anthropic": 5.0, "mistral": 2.0, "local": 1.0}      # pilot caps (owner's OK 2026-12-05: pilot 2-4 USD)


class Ollama(PV.VertexOpenAI):
    """Ollama's OpenAI-compatible endpoint on this computer (no key, no network). One request at a time."""
    URL = "http://127.0.0.1:11434/v1/chat/completions"
    TOOL_NAME_IN_RESULT = True

    def __init__(self, run_dir, workers=1):
        super().__init__(run_dir, workers=1)

    def url(self):
        return self.URL

    def token(self, force=False):
        return ""

    def headers(self):
        return {"Content-Type": "application/json"}

    @classmethod
    def body(cls, model, req):
        b = super().body(model.split(":", 1)[1], req)
        b["temperature"] = 0                                          # local models: deterministic decoding
        return b


def provider(model, run_dir):
    return Ollama(run_dir) if model.startswith("ollama:") else PV.provider_for(model, run_dir)


R0, R1, CF, template_text = D4.R0, D4.R1, D4.CF, D4.template_text


def jobs_for(rec):
    base = R4.with_indication(rec["views"]["base"])
    r1 = R4.r1_view(base, rec["meta"].get("age"))
    out = []
    for cls, view, tag in ((R0, base, "r0"), (R1, r1, "r1"), (CF, base, "cf")):
        v = R4.copy_view(view, R4.rid(rec["scan"], f"pilot-{tag}"))
        out.append(cls({"record_id": v["record_id"], "view": v, "meta": {"scan": rec["scan"], "arm": "flames_ens",
                                                                            "set": rec["set"]}, "a0": None}))
    return out


def pilot_records(records, n):
    dev = sorted((r for r in records if r["set"] == "dev"), key=lambda r: r["scan"])
    met = [r for r in dev if r["meta"]["dis_met"]]
    not_met = [r for r in dev if not r["meta"]["dis_met"]]
    rng = random.Random(SEED)
    rng.shuffle(met)
    rng.shuffle(not_met)
    k = min(len(met), n // 2)                                        # half with the pattern met, where available
    return met[:k] + not_met[:n - k]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", required=True)
    ap.add_argument("--model", required=True, choices=sorted(MODELS))
    ap.add_argument("--n", type=int, default=20)
    a = ap.parse_args()
    records = [json.loads(l) for l in open(a.records, encoding="utf-8") if l.strip()]
    chosen = pilot_records(records, a.n)
    model = MODELS[a.model]
    rd = RN.RUNS / f"v4-pilot-{a.model}"
    rd.mkdir(parents=True, exist_ok=True)
    out = rd / "results.jsonl"
    done = RN.done_keys(out)
    jobs = [j for r in chosen for j in jobs_for(r) if j.key not in done]
    (rd / "template.jsonl").write_text("".join(json.dumps({"scan": r["scan"], "text": template_text(
        R4.with_indication(r["views"]["base"]))}) + "\n" for r in chosen), encoding="utf-8")
    RN.CAP.update(CAP)
    prov = provider(model, rd)
    info = {"model": model, "phase": "v4-pilot", "jobs": len(jobs), "records": [r["scan"] for r in chosen],
            "started": time.time(), "max_tokens": MAX_TOKENS}
    print(f"[v4 pilot] {a.model}: {len(chosen)} records, {len(jobs)} jobs", flush=True)
    if getattr(prov, "batch", False):
        info = RN.run_batch(prov, model, jobs, out, info, MAX_TOKENS)
    else:
        info = RN.run_online(prov, model, jobs, out, info, getattr(prov, "workers", 4), MAX_TOKENS)
    (rd / f"run_info_{int(info['started'])}.json").write_text(json.dumps(info, indent=1))
    print(f"[v4 pilot] done {info['done']}/{info['jobs']}; stopped: {info['stopped']}", flush=True)


if __name__ == "__main__":
    main()
