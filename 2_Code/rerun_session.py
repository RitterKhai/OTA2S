# -*- coding: utf-8 -*-
"""Run one Claude-sizing session with a chosen noise spec.
Usage (from 2_Code):  python rerun_session.py <session_number> <noise_nV>
Same main loop, prompts and evaluator as the original sessions; only the session
number (folder sessionNN), the noise spec and the llm_info date differ."""
import importlib
import sys

session, noise_nv = sys.argv[1], float(sys.argv[2])
sys.argv = ["HK261_04_De2_Claude_Sizing_main.py", session]
import HK261_04_De2_Claude_Sizing_eval as E
E.SPEC_NOISE = noise_nv * 1e-9
M = importlib.import_module("HK261_04_De2_Claude_Sizing_main")
M.LLM_INFO["ngay_su_dung"] = "2026-11-22"
M.main()
