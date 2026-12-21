# -*- coding: utf-8 -*-
"""FF/SS corner check of every TT-feasible design of sessions 11-15 (noise <= 80 nV).
Writes corner_check/corners_feasible.json after every simulation. Run serially from 2_Code."""
import json, os, time
import HK261_04_De2_Claude_Sizing_eval as E
E.SPEC_NOISE = 80e-9
OUT = "corner_check"; os.makedirs(OUT, exist_ok=True)
path = os.path.join(OUT, "corners_feasible.json")
rows = json.load(open(path)) if os.path.exists(path) else []
done = {(r["session"], r["round"], r["corner"]) for r in rows}
for s in range(11, 16):
    for h in json.load(open("session%02d/history.json" % s)):
        if h["fom"] <= 0:
            continue
        rows_tt = (s, h["round"], "tt")
        if rows_tt not in done:
            rows.append({"session": s, "round": h["round"], "corner": "tt", "x": h["x"], "fom": h["fom"], "metrics": h["metrics"], "error": None})
            done.add(rows_tt)
        for c in ("ff", "ss"):
            if (s, h["round"], c) in done:
                continue
            t = time.time()
            fom, m = E.evaluate(h["x"], corner=c)
            rows.append({"session": s, "round": h["round"], "corner": c, "x": h["x"], "fom": fom,
                         "metrics": m, "error": E.LAST_ERROR if fom < 0 else None, "sec": round(time.time() - t)})
            json.dump(rows, open(path, "w"), indent=1)
            print("s%d r%d %s FoM %.2f %s" % (s, h["round"], c, fom, (m or {}).get("Regions")), flush=True)
json.dump(rows, open(path, "w"), indent=1)
print("ALL_CORNERS_DONE", flush=True)
