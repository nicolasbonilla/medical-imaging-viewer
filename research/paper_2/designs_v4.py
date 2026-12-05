"""Paper 2 v4 designs (plan section 3.4). v1-v3 files stay frozen; the v4 arms subclass them and change only what v4 needs.

- R0, R1: v3's D1 (one constrained call), on the naive (R0) or corrected (R1) record.
- CF, code first: v3's D3 (the code writes every measured statement, the model writes two comments, the frozen verifier
  checks them, up to the v1 number of regenerations). Two v4 changes, both in the code-written lines only:
  the "Not provided to the software" line lists the record's own `not_available` (v1 hard-coded "clinical indication" in
  it, which v4 records now carry). The indication is NOT written by the code: the frozen v1 verifier flags any sentence on
  clinical information as unsupported (pilot 2026-12-05), so in CF the indication is in the record only and a model
  comment that mentions it is regenerated or withheld. Stated in the plan as a property of this arm.
- TPL: a fixed template without any model (the base line of what a model adds or removes; cost 0).
"""
import json
import re

from research.agents_benchmark import arms as A
from research.agents_benchmark import config
from research.agents_benchmark import verifier as V
from research.paper_2 import designs as D

LIM_V4 = "Not provided to the software: {items}. This draft is not a diagnosis."


def _join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def skeleton_v4(view, lang="en"):
    f, comp, imp, lim = D.skeleton2(view, lang)
    if lang == "en":
        lim = [LIM_V4.format(items=_join(view.get("not_available") or []))]
    return f, comp, imp, lim


def assemble_v4(view, lang, findings_comment, impression_comment):
    s = A.SECTIONS[lang]
    f, comp, imp, lim = skeleton_v4(view, lang)
    out = [f"## {s['findings']}"] + [f"- {x}" for x in f]
    if findings_comment:
        out += ["", findings_comment]
    if comp:
        out += ["", f"## {s['comparison']}"] + [f"- {x}" for x in comp]
    out += ["", f"## {s['impression']}"] + [f"{i + 1}. {x}" for i, x in enumerate(imp)]
    if impression_comment:
        out += ["", impression_comment]
    out += ["", f"## {s['limitations']}"] + lim
    return "\n".join(out)


class R0(D.D1):
    arm = "R0"


class R1(D.D1):
    arm = "R1"


class CF(D.D3):
    """D3 with the v4 skeleton (assemble_v4) in the message, the check and the delivered text; nothing else changes."""
    arm = "CF"

    def __init__(self, rec, lang="en", payload=None, max_tokens=config.MAX_TOKENS):
        A.Job.__init__(self, rec, lang, payload, max_tokens)
        self.llm_view = self.view
        self.view = D.support_view(self.llm_view)
        self.system = A.SYSTEM_A3
        self.attempts = []
        skel = assemble_v4(self.view, lang, "[FINDINGS_COMMENT]", "[IMPRESSION_COMMENT]")
        self.messages = [{"role": "user", "content": (
            A.user_lang_line(lang) + "\n\nMeasurement record:\n```json\n"
            + json.dumps(self.llm_view, ensure_ascii=False, separators=(",", ":"))
            + "\n```\n\nThe software has written this report; your two comments replace the two markers:\n\n" + skel)}]
        self.pending = True

    def check(self, text):                                   # = D3.check with assemble_v4
        fails = []
        m = A._SLOT.search(text or "")
        if not m:
            return None, ["The answer did not follow the format: [FINDINGS_COMMENT] ... [IMPRESSION_COMMENT] ..."]
        fc, ic = m.group(1).strip(), m.group(2).strip()
        vals = A.placeholder_values(self.view, self.lang)
        for ph in set(re.findall(r"\{([a-z_]+)\}", fc + " " + ic)):
            if ph not in vals:
                fails.append(f"Placeholder {{{ph}}} is not available for this record.")
        if re.search(r"\d", re.sub(r"\{[a-z_]+\}", "", fc + " " + ic)):
            fails.append("Digits are not allowed in the comments; use a placeholder or no number.")
        for k, v in vals.items():
            fc, ic = fc.replace("{" + k + "}", v), ic.replace("{" + k + "}", v)
        if re.search(r"^\s*#", fc + "\n" + ic, re.M):
            fails.append("Headings are not allowed in the comments.")
        assembled = assemble_v4(self.view, self.lang, fc, ic)
        res = V.verify(assembled, None, self.view)
        for e in res["elements"]:
            fails.append(f"{e['detail']} (in: \"{e['unit']}\")")
        return assembled, fails

    def consume(self, resp):                                # = D3.consume with assemble_v4 (the blocked text too)
        self.record_call(resp)
        if resp.get("error"):
            return self.fail(resp["error"])
        text = resp.get("text") or ""
        assembled, fails = self.check(text)
        self.attempts.append({"text": text, "failures": fails})
        if not fails:
            self.done = True
            self.result = {"status": "ok", "a3_outcome": f"passed_{len(self.attempts) - 1}", "model_text": text,
                           "authored": assembled, "delivered": A.DISCLAIMER[self.lang] + "\n\n" + assembled,
                           "attempts": self.attempts}
            return
        if len(self.attempts) <= config.A3_MAX_REGENERATIONS:
            self.messages.append({"role": "assistant", "content": text or "(empty)"})
            self.messages.append({"role": "user", "content": "Your comments failed the automatic check:\n- "
                                  + "\n- ".join(fails[:12]) + "\nRewrite both comments, fixing every point, in the same "
                                                              "format."})
            self.pending = True
            return
        blocked = assemble_v4(self.view, self.lang, "", "")
        self.done = True
        self.result = {"status": "ok", "a3_outcome": "blocked", "model_text": text, "authored": blocked,
                       "delivered": A.DISCLAIMER[self.lang] + "\n\n" + blocked + "\n\n" + A.WITHHELD[self.lang],
                       "attempts": self.attempts}

    def code_texts(self):                                   # = D3.code_texts with assemble_v4
        return [ln for ln in assemble_v4(self.view, self.lang, "", "").split("\n") if ln.strip() and not ln.startswith("#")]


def template_text(view):
    """TPL: a fixed sentence that says 'met' whenever the tool's count is met; no model."""
    d = view["dis"]
    if d.get("status") != "evaluated":
        return "Dissemination in space was not assessed."
    regions = ", ".join(k.lower() for k, v in d["region_presence"].items() if v) or "none"
    return ("Brain dissemination in space: met (" + regions + ")." if d["dis_met_brain"]
            else "Brain dissemination in space: not met (" + regions + ").")
