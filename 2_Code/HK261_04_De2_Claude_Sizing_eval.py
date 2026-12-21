# -*- coding: utf-8 -*-
"""
HK261_04_De2_Claude_Sizing_eval.py - Python <-> Ocean bridge for OTA2S
(two-stage Miller OTA, cell HK261_04/OTA2S_TB, tsmcN65 nch_lvt/pch_lvt).
Based on OTA5T_eval.py of the course sample.

The sizing problem is set as in the two reference papers, so that the results
can be compared with theirs:
  [1] R. Rashid, N. Nambath, IEEE TCAS-II, vol. 69, no. 1, 2022 (hybrid PSO, minimum area)
  [2] Y. Yang et al., IEEE TCAS-II, vol. 71, no. 4, 2024 (NN + PSO-LDIW, area and power)
Both use 65 nm, VDD = 1.1 V, CL = 200 fF, CC = 0.3*CL = 60 fF, L = 60 nm for every
transistor, and the widths W1,2  W3,4  W5,8  W6  W7 and Ibias as decision variables.
Name map (papers -> this testbench): W5,8 -> W56 (M5 tail, M6 bias diode),
W6 (PMOS second stage) -> W8, W7 -> W7.

One evaluation = write OTA2S_circuit_params.txt -> run ocean
(HK261_04_De2_Claude-Sizing_ocn.ocn) -> read Result_OTA2S.txt -> objective.
Written for the course VM (Python 3.7, numpy 1.15, pandas 0.23).
Before the first run: build cell OTA2S_TB and create its ADE L netlist
(virtuoso_batch/ota2s_build_schematic.il + ota2s_netlist.ocn).

Run alone to simulate ONE design:
    python HK261_04_De2_Claude_Sizing_eval.py              starting design, TT
    python HK261_04_De2_Claude_Sizing_eval.py ss           starting design, corner tt/ff/ss/fs/sf
    python HK261_04_De2_Claude_Sizing_eval.py tt ref2      design of [2] (or ref1) on this setup
"""
import os
import sys
import math
import re
import subprocess

# ----------------------------------------------------------------------
# 1) Decision variables: name, unit, lower bound, upper bound ([2] Table I)
# ----------------------------------------------------------------------
VAR_NAMES = ["W12", "W34", "W56", "W7", "W8", "IB"]
VAR_UNITS = ["um", "um", "um", "um", "um", "uA"]
BOUNDS = [(0.12, 1.2),    # W12 (um)  input pair M1, M2
          (0.12, 1.2),    # W34 (um)  PMOS mirror load M3, M4
          (0.12, 1.2),    # W56 (um)  tail M5 and bias diode M6
          (0.12, 1.2),    # W7  (um)  second-stage NMOS current source M7
          (0.12, 1.2),    # W8  (um)  second-stage PMOS common source M8
          (10.0, 40.0)]   # IB  (uA)  bias current = tail current (M5 = M6)

# Fixed sizes ([1] Sec. IV, [2] Table I and Sec. IV)
L_UM = 0.06      # um, length of every transistor
CC = 60e-15      # F, Miller capacitor = 0.3 * CL

# Fixed test conditions
VDD = 1.1        # V
VCM = 0.75       # V, input common mode: middle of [2]'s 0.7-0.8 V, inside [1]'s 0.6-1.0 V
CL = 200e-15     # F, load capacitor
TEMP = 27.0      # degC
CORNERS = {"tt": "tt_lib", "ff": "ff_lib", "ss": "ss_lib", "fs": "fs_lib", "sf": "sf_lib"}
VSLO = 0.6       # V, slew-rate test: unity-gain buffer, input step 0.6 V -> 0.9 V -> 0.6 V
VSHI = 0.9       # V  (inside the 0.6-1.0 V input range of [1])

# Metrics in the ORDER ocean writes them to Result_OTA2S.txt
# (SRrise/SRfall: 10-90 % slew rate in V/s; Noise: input-referred at 1 MHz in V/sqrt(Hz);
#  Regions: 8-digit operating-region code of M1..M8, 0 off, 1 triode, 2 saturation,
#  3 subthreshold, 4 breakdown, 9 not available)
METRIC_NAMES = ["cond", "Itotal", "Gain", "UGB", "PM", "F3dB", "Vout", "SRrise", "SRfall", "Noise",
                "Regions"]

# Specifications, common to [1] and [2]. Kept fixed for every LLM session.
SPEC_GAIN_DB = 20.0      # Gain  >= 20 dB
SPEC_UGB_HZ = 100e6      # UGB   >= 100 MHz
SPEC_PM_DEG = 60.0       # PM    >= 60 deg
SPEC_POWER_W = 150e-6    # Power <= 150 uW ([1] Table III, [2] Table II; [1] Table I prints 400 uW)
SPEC_AREA_UM2 = 1.0      # Area  <= 1 um^2
SPEC_SR_VPS = 100e6      # SR    >= 100 V/us, the slower of the rising and falling edges
SPEC_NOISE = 80e-9       # input noise at 1 MHz <= 80 nV/sqrt(Hz): the [2] Table II TT value (79.2), used for sessions 11-15. Sessions 01-06 used 60 ([1] Table I, [2] Eq. 2;
                         # [2] Table II prints <= 80)
# Not used: f3dB >= 10 MHz ([1] only; [2] does not use it).

# Objective, as [1] and the single-objective case of [2] (Table III): minimise
# Area = sum of W*L over the eight transistors. FoM = 1/Area (1/um^2) is MAXIMISED.

# Published designs, in this file's variable order [W12, W34, W56, W7, W8, IB]
REF_DESIGNS = {"ref1": [0.266, 0.783, 0.126, 0.191, 1.115, 29.7],    # [1] Table II
               "ref2": [0.361, 0.194, 0.158, 0.207, 0.654, 22.82]}   # [2] Sec. III-D
X_START = [0.6, 0.6, 0.6, 0.6, 0.6, 25.0]   # hand-picked starting design (round 0)

PARAM_FILE = "OTA2S_circuit_params.txt"
RESULT_FILE = "Result_OTA2S.txt"
OCEAN_FILE = "HK261_04_De2_Claude-Sizing_ocn.ocn"
OCEAN_TIMEOUT_S = 600    # one Ocean invocation performs AC/noise + transient
LAST_ERROR = None         # last process/parse error, for debugging and Random Search logs
OCEAN_CONSOLE_LOG = "ocean_console.log"


def validate_candidate(x, check_bounds=True):
    """Validate six finite real design variables, in um/uA (same order as GitHub).

    Invalid input raises ValueError, BEFORE any file is written or Spectre is run.
    No silent clipping of an optimizer's proposed design.
    """
    if not isinstance(x, (list, tuple)) or len(x) != len(VAR_NAMES):
        raise ValueError("Expected exactly %d design variables: %s" %
                         (len(VAR_NAMES), ", ".join(VAR_NAMES)))
    result = []
    for name, raw, (lo, hi) in zip(VAR_NAMES, x, BOUNDS):
        if isinstance(raw, bool):
            raise ValueError("%s: boolean is not a design variable" % name)
        try:
            val = float(raw)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("%s: not a number: %r" % (name, raw))
        if not math.isfinite(val):
            raise ValueError("%s must be finite, got %r" % (name, raw))
        if check_bounds and not (lo <= val <= hi):
            raise ValueError("%s=%s outside [%s, %s] %s" %
                             (name, val, lo, hi, VAR_UNITS[VAR_NAMES.index(name)]))
        result.append(val)
    return result


def clip(x):
    """Clip six *finite* variables to published bounds; retained for Claude main.

    Claude main records whether it clipped a proposed design. Never clip silently
    inside evaluate(), since RS and Claude must measure the same actual vector.
    """
    vals = validate_candidate(x, check_bounds=False)
    return [min(max(v, lo), hi) for v, (lo, hi) in zip(vals, BOUNDS)]


def write_params(x, corner="tt", temp=TEMP):
    """Write 19 newline-separated input fields expected by original GitHub OCN.

    Strict ordering: W12 L12 W34 L34 W56 L56 W7 L7 W8 L8 CC IB
    VDD VCM CL CORNER TEMP VSLO VSHI.  W/L/IB in SI units.
    """
    vals = validate_candidate(x)
    if corner not in CORNERS:
        raise ValueError("Unsupported corner %r, choose %s" %
                         (corner, ", ".join(sorted(CORNERS))))
    if isinstance(temp, bool) or not math.isfinite(float(temp)):
        raise ValueError("Temperature must be a finite number")
    d = dict(zip(VAR_NAMES, vals))
    um, L = 1e-6, L_UM * 1e-6
    values = [d["W12"] * um, L, d["W34"] * um, L, d["W56"] * um, L,
              d["W7"] * um, L, d["W8"] * um, L, CC, d["IB"] * 1e-6,
              VDD, VCM, CL, CORNERS[corner], float(temp), VSLO, VSHI]
    # Atomic replace, so an interrupted writer cannot leave half a parameter file.
    tmp_path = PARAM_FILE + ".tmp"
    with open(tmp_path, "w") as f:
        for v in values:
            f.write("\n%s" % v)  # preserves the original Ocean fscanf format
    os.replace(tmp_path, PARAM_FILE)


def _set_error(message):
    global LAST_ERROR
    LAST_ERROR = message
    return False


def run_ocean():
    """Run the *unchanged GitHub OCN*, safely. Return True only on exit code 0.

    Keeps original ocean_run.log; sends console diagnostics to
    ocean_console.log. Result file is deleted before every run: no stale data.
    Python 3.7+; never invoke shell interpolation via os.system().
    """
    global LAST_ERROR
    LAST_ERROR = None
    # Ensure that both the result and diagnostics belong to THIS candidate.
    for path in (RESULT_FILE, "ocean_run.log", OCEAN_CONSOLE_LOG):
        if os.path.isfile(path):
            os.remove(path)
    try:
        with open(OCEAN_CONSOLE_LOG, "w") as console:
            proc = subprocess.run(
                ["ocean", "-nograph", "-log", "ocean_run.log", "-restore", OCEAN_FILE],
                stdin=subprocess.DEVNULL, stdout=console, stderr=subprocess.STDOUT,
                timeout=OCEAN_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return _set_error("OCEAN timed out after %s seconds; inspect ocean_run.log" % OCEAN_TIMEOUT_S)
    except OSError as exc:
        return _set_error("Cannot launch OCEAN: %s" % exc)
    if proc.returncode != 0:
        return _set_error("OCEAN returned exit code %s; inspect ocean_run.log and %s" %
                          (proc.returncode, OCEAN_CONSOLE_LOG))
    if not os.path.isfile(RESULT_FILE):
        return _set_error("OCEAN exited 0, but %s was not created" % RESULT_FILE)
    return True


def read_result():
    """Read 10 finite numeric metrics and an 8-digit M1..M8 region string.

    Do not accept partial, stale, malformed, NaN, Inf or placeholder output as
    a successful simulation.  Return None and set LAST_ERROR on failure.
    """
    global LAST_ERROR
    if not os.path.isfile(RESULT_FILE):
        _set_error("Missing %s" % RESULT_FILE)
        return None
    try:
        with open(RESULT_FILE, "r") as f:
            tokens = f.read().split()
        if len(tokens) != len(METRIC_NAMES):
            _set_error("Expected %d OCEAN fields, received %d" %
                       (len(METRIC_NAMES), len(tokens)))
            return None
        values = [float(token) for token in tokens[:-1]]
        if not all(math.isfinite(v) for v in values):
            _set_error("OCEAN produced NaN or Inf")
            return None
        regions = tokens[-1]
        if not re.match(r"^[0-9]{8}$", regions):
            _set_error("Invalid eight-digit transistor region code: %r" % regions)
            return None
        m = dict(zip(METRIC_NAMES[:-1], values))
        m["Regions"] = regions
        if m["cond"] not in (0.0, 1.0):
            _set_error("Invalid cond: %s" % m["cond"])
            return None
        if (m["cond"] == 1.0) != (regions == "22222222"):
            _set_error("cond and M1..M8 region code disagree")
            return None
        return m
    except (OSError, ValueError, OverflowError) as exc:
        _set_error("Could not parse %s: %s" % (RESULT_FILE, exc))
        return None


def gate_area(x):
    """Area in um^2, sum(W*L) for M1..M8; unchanged from GitHub."""
    d = dict(zip(VAR_NAMES, validate_candidate(x)))
    return L_UM * (2 * d["W12"] + 2 * d["W34"] +
                   2 * d["W56"] + d["W7"] + d["W8"])


def _metrics_valid(m):
    """Distinguish Ocean missing-data sentinels from genuine spec violations."""
    required = ("cond", "Itotal", "Gain", "UGB", "PM", "Vout",
                "SRrise", "SRfall", "Noise", "Power", "Area", "SR")
    if not isinstance(m, dict):
        return False
    try:
        if not all(isinstance(m[k], (int, float)) and math.isfinite(m[k]) for k in required):
            return False
        if (m["cond"] not in (0, 1) or m["Itotal"] <= 0 or
                m["Gain"] <= 0 or m["UGB"] <= 0 or m["PM"] == -1 or
                m["SRrise"] <= 0 or m["SRfall"] <= 0 or m["Noise"] <= 0 or
                m["Power"] <= 0 or m["Area"] <= 0 or m["SR"] <= 0):
            return False
    except (KeyError, TypeError, ValueError):
        return False
    return True


def is_feasible(m):
    """Same GitHub specs; SPEC_NOISE is overrideable for explicit 60/80 comparisons."""
    return (_metrics_valid(m) and m["cond"] == 1 and
            m["Gain"] >= SPEC_GAIN_DB and m["UGB"] >= SPEC_UGB_HZ and
            m["PM"] >= SPEC_PM_DEG and m["Power"] <= SPEC_POWER_W and
            m["Area"] <= SPEC_AREA_UM2 and m["SR"] >= SPEC_SR_VPS and
            m["Noise"] <= SPEC_NOISE)


def objective(m):
    """MAXIMISE 1/Area if feasible; 0 = valid simulation but infeasible;
    -1 = simulation/required-measurement failure (same GitHub convention)."""
    if not _metrics_valid(m):
        return -1.0
    if not is_feasible(m):
        return 0.0
    return 1.0 / m["Area"]


def evaluate(x, corner="tt", temp=TEMP):
    """Original public API: evaluate(x, corner, temp) -> (FoM, metrics | None).

    Raises ValueError for invalid designs; returns (-1, None) for Ocean/Spectre
    failures. Call only serially from ONE 2_Code working directory, since Ocean
    uses fixed param/result paths.
    """
    validate_candidate(x)             # prevent invalid designs entering Spectre
    write_params(x, corner, temp)
    if not run_ocean():
        return -1.0, None
    m = read_result()
    if m is None:
        return -1.0, None
    m["Power"] = VDD * m["Itotal"] if m["Itotal"] > 0 else -1.0
    m["Area"] = gate_area(x)
    m["SR"] = min(m["SRrise"], m["SRfall"])
    score = objective(m)
    if score < 0:
        _set_error("OCEAN finished, but at least one required measurement is invalid")
    return score, m


if __name__ == "__main__":
    corner = sys.argv[1] if len(sys.argv) > 1 else "tt"
    name = sys.argv[2] if len(sys.argv) > 2 else "start"
    x0 = REF_DESIGNS.get(name, X_START)
    fom, m = evaluate(x0, corner)
    print("Corner :", corner, " design:", name)
    print("Design :", dict(zip(VAR_NAMES, x0)))
    print("Metrics:", m)
    print("FoM    :", fom)
    if fom < 0:
        print("Error  :", LAST_ERROR)
        sys.exit(1)
