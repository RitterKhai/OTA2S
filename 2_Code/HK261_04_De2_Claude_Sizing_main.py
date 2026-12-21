# -*- coding: utf-8 -*-
"""
HK261_04_De2_Claude_Sizing_main.py - LLM-in-the-loop sizing of OTA2S
(two-stage Miller OTA, cell HK261_04/OTA2S_TB) with Claude.
Based on OTA5T_LLM_main.py of the course sample.

The sizing problem (variables, ranges, conditions, specs, minimum-area objective) is the
one of the reference papers [1] and [2]; see the eval file.

Each round:  prompt (task + specs + history)  ->  the LLM answers a JSON design
             ->  Spectre simulation (HK261_04_De2_Claude_Sizing_eval.py)  ->  the result
             goes into the history of the next prompt.

MODE = "manual": no API key, no internet needed on the VM.
    1) python HK261_04_De2_Claude_Sizing_main.py
           -> writes sessionNN/llm_log/roundKK_prompt.txt
    2) paste that prompt into a NEW Claude conversation (one conversation per round:
       the prompt already holds the whole history), then paste the whole answer
       into sessionNN/llm_log/roundKK_response.txt
    3) python HK261_04_De2_Claude_Sizing_main.py
           -> simulates it and writes the next prompt
    Repeat until N_ROUNDS rounds are done; the last call writes the Excel file and the plot.
    Results: session<NN>/ (history.json, llm_info.json, llm_log/, <TAG>_rounds.xlsx,
    <TAG>_convergence.png, copies of the scripts).

After a session, re-simulate its best design at TT, FF and SS:
    python HK261_04_De2_Claude_Sizing_main.py corners      -> <TAG>_corners.xlsx

MODE = "api": calls an OpenAI-compatible chat endpoint (unchanged from the sample).
    Set API_URL, MODEL and, if needed, the environment variable LLM_API_KEY.

Security (course rule): the prompt holds only variable names, ranges, specs and
simulation numbers. Never paste the netlist, model files or other PDK content
into an online LLM.
"""
import os
import re
import sys
import shutil
import json
import datetime as dt
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import HK261_04_De2_Claude_Sizing_eval as E

# ---------------- settings ----------------
PREFIX = "HK261_04_De2_Claude-Sizing"   # <Hoc ky>_<Nhom>_<De>_<LLM-Khau>
SESSION = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 1   # session index (python main.py 2)
N_ROUNDS = 10                           # rounds per session (the brief suggests 5-20)
MODE = "manual"                         # "manual" or "api"
API_URL = os.environ.get("OTA2S_API_URL", "http://localhost:11434/v1/chat/completions")   # MODE = "api" only
MODEL = "qwen2.5:7b"                                          # MODE = "api" only
TEMPERATURE = 0.2                                             # MODE = "api" only

# LLM record required by the brief (section 3.2). Fill in BEFORE round 1 of each session;
# it is saved once in session<NN>/llm_info.json. Write the date by hand: the VM clock
# may be off, so the times in history.json are only for ordering the rounds.
LLM_INFO = {"ten": "Claude",
            "phien_ban": "Claude Haiku 5.5 (claude-haiku-5-5)",
            "nha_cung_cap": "Anthropic",
            "che_do": "Claude Code subagent (general-purpose, model haiku), a fresh conversation for every round; "
                      "it sees only the round prompt file plus the one-line note below",
            "temperature": None,        # not settable in this mode (harness default)
            "ngay_su_dung": "2026-11-09",
            "ghi_chu": "Text sent to the subagent = the line 'Answer the request below exactly as it "
                       "asks. Do not use any tools.' followed by a blank line and the prompt file, verbatim."}

TAG = "%s_session%02d" % (PREFIX, SESSION)
RUN_DIR = "session%02d" % SESSION         # short folder name, full tag on files
LOG_DIR = os.path.join(RUN_DIR, "llm_log")
STATE = os.path.join(RUN_DIR, "history.json")
X0 = E.X_START                           # round 0 design [W12, W34, W56, W7, W8, IB]

TASK = """You are an experienced analog IC designer. Size a two-stage Miller-compensated OTA
in a 65 nm CMOS process ({vdd:g} V supply). Circuit:
- First stage: NMOS input pair M1/M2 (width W12) with a PMOS current-mirror load M3/M4
  (width W34). M3 is diode-connected; the first-stage output vo1 is the drain of M2 and M4.
- Bias: NMOS tail current source M5 mirrored from the diode-connected M6 (both width W56);
  the bias current IB flows into M6, so the tail current equals IB.
- Second stage: PMOS common-source transistor M8 (width W8) with its gate on vo1, loaded by
  the NMOS current source M7 (width W7) whose gate is on the M6 bias line, so the M7 current
  is IB * W7 / W56.
- Every transistor has L = {l_nm:g} nm. Miller capacitor CC = {cc_ff:g} fF from vo1 to the
  output; load capacitance {cl:g} fF.
Input common-mode {vcm:g} V, 27 C, typical corner. Itotal is the supply current
(tail M5 + bias branch M6 + second stage M7), Power = VDD * Itotal, Area is the sum
of W*L over the eight transistors, and Vout is the DC output voltage (a DC-only
unity-gain loop in the testbench keeps it near the input common mode).
Reg gives the operating region of M1..M8 in order (2 = saturation, 1 = triode,
3 = subthreshold, 0 = off); cond = 1 only when all eight digits are 2.

Design variables and allowed ranges:
{bounds}

Specifications: all eight transistors in saturation (cond = 1), DC gain >= {gain:g} dB,
unity-gain bandwidth UGB >= {ugb:g} MHz, phase margin PM >= {pm:g} deg,
slew rate SR >= {sr:g} V/us (unity-gain buffer, {vslo:g} V -> {vshi:g} V input step, 10-90 %,
the slower of the rising and falling edges), input-referred noise at 1 MHz <= {noise:g} nV/sqrt(Hz),
Power <= {pmax:g} uW, Area <= {amax:g} um^2.
Objective: minimise Area while meeting every specification. FoM = 1 / Area[um^2]
(higher is better; FoM = 0 means a specification is violated, -1 means the simulation failed).

Designs simulated so far (Spectre results):
{history}

Propose ONE new design that you expect to improve the FoM while meeting all specifications.
Reply with a short reasoning (at most 3 sentences), then a JSON object on its own line with
exactly these keys (numbers only, units as in the table):
{keys}"""


def bounds_text():
    return "\n".join("  %-4s [%s]: %g .. %g" % (n, u, lo, hi)
                     for n, u, (lo, hi) in zip(E.VAR_NAMES, E.VAR_UNITS, E.BOUNDS))


def history_text(hist):
    head = "  round | " + " ".join("%6s" % n for n in E.VAR_NAMES) + \
           " | cond      Reg Itot(uA)  P(uW) Gain(dB) F3dB(MHz) UGB(MHz) PM(deg) SR(V/us)" + \
           " Noise(nV/rtHz) Vout(V) Area(um2) |    FoM"
    lines = [head]
    for h in hist:
        m = h["metrics"]
        if m is None:
            res = "  simulation failed" + " " * 97
        else:
            sr = m["SR"] * 1e-6 if m["SR"] > 0 else -1.0          # -1 = not measurable
            nz = m["Noise"] * 1e9 if m["Noise"] > 0 else -1.0
            res = "  %d %8s %8.1f %6.1f %8.2f %9.2f %8.2f %7.1f %8.1f %14.1f %7.3f %9.3f " % (
                m["cond"], m["Regions"], m["Itotal"] * 1e6, m["Power"] * 1e6, m["Gain"],
                m["F3dB"] * 1e-6, m["UGB"] * 1e-6, m["PM"], sr, nz, m["Vout"], m["Area"])
        lines.append("  %5d | " % h["round"] + " ".join("%6.3g" % v for v in h["x"]) +
                     " |" + res + "| %7.2f" % h["fom"])
    return "\n".join(lines)


def make_prompt(hist):
    keys = json.dumps({n: 0.0 for n in E.VAR_NAMES})
    return TASK.format(vdd=E.VDD, l_nm=E.L_UM * 1e3, cc_ff=E.CC * 1e15, cl=E.CL * 1e15,
                       vcm=E.VCM, bounds=bounds_text(), gain=E.SPEC_GAIN_DB,
                       ugb=E.SPEC_UGB_HZ * 1e-6, pm=E.SPEC_PM_DEG, sr=E.SPEC_SR_VPS * 1e-6,
                       vslo=E.VSLO, vshi=E.VSHI, noise=E.SPEC_NOISE * 1e9,
                       pmax=E.SPEC_POWER_W * 1e6, amax=E.SPEC_AREA_UM2,
                       history=history_text(hist), keys=keys)


def parse_design(text):
    """Take the LAST {...} block of the answer and read the design variables from it."""
    blocks = re.findall(r"\{[^{}]*\}", text)
    if not blocks:
        raise ValueError("no JSON object found in the LLM answer")
    d = json.loads(blocks[-1])
    raw = [float(d[n]) for n in E.VAR_NAMES]         # KeyError if a variable is missing
    return E.clip(raw), raw                          # (clipped to bounds, raw answer)


def call_api(prompt):
    """OpenAI-compatible /chat/completions call using only the standard library."""
    import urllib.request
    body = json.dumps({"model": MODEL, "temperature": TEMPERATURE,
                       "messages": [{"role": "user", "content": prompt}]}).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + os.environ.get("LLM_API_KEY", "none")})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"]


def path(k, kind):
    return os.path.join(LOG_DIR, "round%02d_%s.txt" % (k, kind))


def save_state(hist):
    with open(STATE, "w") as f:
        json.dump(hist, f, indent=1)


def metric_cells(m):
    """Metrics of one simulation as report cells, with the units of the column names."""
    m = m or {}
    return [m.get("cond"), m.get("Regions"), m.get("Itotal", 0) * 1e6, m.get("Power", 0) * 1e6,
            m.get("Gain"),
            m.get("F3dB", 0) * 1e-6, m.get("UGB", 0) * 1e-6, m.get("PM"),
            m.get("SRrise", 0) * 1e-6, m.get("SRfall", 0) * 1e-6, m.get("SR", 0) * 1e-6,
            m.get("Noise", 0) * 1e9, m.get("Vout"), m.get("Area")]


METRIC_COLS = ["cond", "Regions M1-M8", "Itotal (uA)", "Power (uW)", "Gain (dB)", "F3dB (MHz)",
               "UGB (MHz)",
               "PM (deg)", "SR rise (V/us)", "SR fall (V/us)", "SR (V/us)",
               "Noise 1MHz (nV/sqrt(Hz))", "Vout (V)", "Area (um2)"]


def export(hist):
    dev = ["%s (%s)" % (n, u) for n, u in zip(E.VAR_NAMES, E.VAR_UNITS)]
    rows = []
    for h in hist:
        rows.append([h["round"], h.get("time", ""), h["fom"]] + h["x"] + metric_cells(h["metrics"]) +
                    [h.get("clipped", False)])
    cols = ["Round", "Time", "Objective Function"] + dev + METRIC_COLS + ["Clipped to bounds"]
    df = pd.DataFrame(rows, columns=cols)
    df["Best so far"] = df["Objective Function"].cummax()
    df.to_excel(os.path.join(RUN_DIR, TAG + "_rounds.xlsx"), index=False)
    plt.figure(figsize=(5, 3.5))
    plt.plot(df["Round"], df["Objective Function"], "o", label="design of the round")
    plt.plot(df["Round"], df["Best so far"], "-", label="best so far")
    plt.xlabel("Round")
    plt.ylabel("FoM = 1/Area (1/um^2)")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(RUN_DIR, TAG + "_convergence.png"), dpi=200)
    print("Done. Results in", RUN_DIR)


def verify_corners():
    """Re-simulate the best design of this session at TT, FF and SS -> <TAG>_corners.xlsx."""
    if not os.path.exists(STATE):
        print("No %s yet: run a session first." % STATE)
        return
    hist = json.load(open(STATE))
    best = max(hist, key=lambda h: h["fom"])         # first round with the highest FoM
    print("Best design: round %d, FoM %.1f, %s" % (best["round"], best["fom"],
                                                   dict(zip(E.VAR_NAMES, best["x"]))))
    rows = []
    for corner in ("tt", "ff", "ss"):
        fom, m = E.evaluate(best["x"], corner=corner)
        print("  %s: FoM = %.1f  metrics = %s" % (corner.upper(), fom, m))
        rows.append([corner.upper(), best["round"], fom] + best["x"] + metric_cells(m))
    dev = ["%s (%s)" % (n, u) for n, u in zip(E.VAR_NAMES, E.VAR_UNITS)]
    df = pd.DataFrame(rows, columns=["Corner", "Round", "Objective Function"] + dev + METRIC_COLS)
    df.to_excel(os.path.join(RUN_DIR, TAG + "_corners.xlsx"), index=False)
    print("Corner check written to", os.path.join(RUN_DIR, TAG + "_corners.xlsx"))


def main():
    if not os.path.isdir(LOG_DIR):
        os.makedirs(LOG_DIR)
    if os.path.exists(STATE):
        hist = json.load(open(STATE))
    else:                                   # round 0: simulate the hand-picked design
        for f in (os.path.basename(__file__), "HK261_04_De2_Claude_Sizing_eval.py", E.OCEAN_FILE):
            shutil.copy2(f, RUN_DIR)     # keep the scripts that produced this session
        with open(os.path.join(RUN_DIR, "llm_info.json"), "w") as f:
            json.dump(LLM_INFO, f, indent=1, ensure_ascii=False)
        print("Round 0: simulating the starting design ...")
        fom, m = E.evaluate(X0)
        hist = [{"round": 0, "x": X0, "metrics": m, "fom": fom, "time": str(dt.datetime.now())}]
        save_state(hist)

    while True:
        k = hist[-1]["round"] + 1
        if k > N_ROUNDS:
            export(hist)
            return
        if not os.path.exists(path(k, "prompt")):
            with open(path(k, "prompt"), "w") as f:
                f.write(make_prompt(hist))
        prompt = open(path(k, "prompt")).read()
        if not os.path.exists(path(k, "response")):
            if MODE == "api":
                answer = call_api(prompt)
                with open(path(k, "response"), "w") as f:
                    f.write(answer)
            else:
                print(prompt)
                print("\n>>> Copy the prompt above (also saved in %s) into a NEW Claude conversation," % path(k, "prompt"))
                print(">>> paste its whole answer into %s, then run this script again." % path(k, "response"))
                return
        answer = open(path(k, "response")).read()
        try:
            x, raw = parse_design(answer)
        except Exception as err:
            print("Round %d: cannot read the answer (%s). Fix %s and run again."
                  % (k, err, path(k, "response")))
            return
        print("Round %d: simulating %s" % (k, dict(zip(E.VAR_NAMES, x))))
        fom, m = E.evaluate(x)
        hist.append({"round": k, "x": x, "metrics": m, "fom": fom,
                     "clipped": x != raw, "time": str(dt.datetime.now())})
        save_state(hist)
        print("Round %d: FoM = %.1f  metrics = %s" % (k, fom, m))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "corners":
        verify_corners()
    else:
        main()
