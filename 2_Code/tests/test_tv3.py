# -*- coding: utf-8 -*-
"""Unit tests do NOT require Cadence and NEVER claim Spectre validation."""
import json
import math
import importlib.util
import os
import tempfile
import types
import unittest
from unittest import mock

import HK261_04_De2_Claude_Sizing_eval as E
import HK261_04_De2_RS_main as RS


VALID = [0.6, 0.2, 0.15, 0.36, 1.0, 27.0]


def make_result(noise=78e-9, regions="22222222", cond=1):
    return [cond, 100e-6, 22.42, 169.79e6, 60.16, 10e6,
            .75, 130e6, 118e6, noise, regions]


class TV3Tests(unittest.TestCase):
    def setUp(self):
        self.old_cwd = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        self.original_noise = E.SPEC_NOISE

    def tearDown(self):
        E.SPEC_NOISE = self.original_noise
        os.chdir(self.old_cwd)
        self.tmp.cleanup()

    def put_result(self, vals):
        with open(E.RESULT_FILE, "w") as f:
            for v in vals:
                f.write(str(v) + "\n")

    def test_01_valid_design_and_area(self):
        self.assertEqual(E.validate_candidate(VALID), VALID)
        self.assertAlmostEqual(E.gate_area(VALID), .1956, places=10)

    def test_02_wrong_length(self):
        for v in ([0.6], [0.6] * 7, None, "0.6"):
            with self.assertRaises(ValueError):
                E.validate_candidate(v)

    def test_03_nan_inf_bool_rejected(self):
        for v in (float('nan'), float('inf'), -float('inf'), True):
            x = VALID[:]
            x[0] = v
            with self.assertRaises(ValueError):
                E.validate_candidate(x)

    def test_04_out_of_bounds_and_clip(self):
        x = VALID[:]
        x[0] = 99
        with self.assertRaises(ValueError):
            E.validate_candidate(x)
        self.assertEqual(E.clip(x)[0], E.BOUNDS[0][1])

    def test_05_param_contract_19_values_and_units(self):
        E.write_params(VALID, corner="ss")
        with open(E.PARAM_FILE) as f:
            values = f.read().split()
        self.assertEqual(len(values), 19)
        self.assertAlmostEqual(float(values[0]), .6e-6)
        self.assertAlmostEqual(float(values[1]), 60e-9)
        self.assertAlmostEqual(float(values[10]), 60e-15)
        self.assertAlmostEqual(float(values[11]), 27e-6)
        self.assertEqual(values[15], "ss_lib")

    def test_06_bad_corner_rejected(self):
        with self.assertRaises(ValueError):
            E.write_params(VALID, corner="oops")

    def test_07_valid_result_and_region_digits(self):
        self.put_result(make_result())
        m = E.read_result()
        self.assertEqual(m["Regions"], "22222222")
        self.assertEqual(m["cond"], 1)
        self.assertAlmostEqual(m["Noise"], 78e-9)

    def test_08_zero_prefix_regions_preserved(self):
        self.put_result(make_result(regions="02222222", cond=0))
        m = E.read_result()
        self.assertEqual(m["Regions"], "02222222")

    def test_09_nan_inf_and_missing_data_rejected(self):
        for bad in ("nan", "inf", "-inf"):
            v = make_result()
            v[9] = bad
            self.put_result(v)
            self.assertIsNone(E.read_result())
        self.put_result([1,2])
        self.assertIsNone(E.read_result())

    def test_10_ocean_result_missing_and_parse_error(self):
        self.assertIsNone(E.read_result())
        self.assertIn("Missing", E.LAST_ERROR)
        self.put_result(make_result(regions="wrong"))
        self.assertIsNone(E.read_result())

    def test_11_objective_80_vs_60_noise(self):
        m = dict(zip(E.METRIC_NAMES, make_result()))
        m.update({"Power": 110e-6, "Area": .1956, "SR": 118e6})
        E.SPEC_NOISE = 80e-9
        self.assertAlmostEqual(E.objective(m), 1/.1956)
        E.SPEC_NOISE = 60e-9
        self.assertEqual(E.objective(m), 0)

    def test_12_objective_invalid_physical_metrics(self):
        m = dict(zip(E.METRIC_NAMES, make_result()))
        m.update({"Power": 110e-6, "Area": .1956, "SR": 118e6})
        for field, val in (("Noise", float('nan')), ("Itotal", 0), ("Area", 0),
                           ("SR", float('inf')), ("PM", -1)):
            bad = m.copy()
            bad[field] = val
            self.assertEqual(E.objective(bad), -1, (field, val))

    def test_13_ocean_nonzero_exit_removes_stale_result(self):
        self.put_result(make_result())
        p = types.SimpleNamespace(returncode=32)
        with mock.patch.object(E.subprocess, "run", return_value=p):
            self.assertFalse(E.run_ocean())
        self.assertFalse(os.path.exists(E.RESULT_FILE))
        self.assertIn("exit code 32", E.LAST_ERROR)

    def test_14_ocean_not_installed(self):
        with mock.patch.object(E.subprocess, "run", side_effect=FileNotFoundError("ocean")):
            self.assertFalse(E.run_ocean())
        self.assertIn("Cannot launch", E.LAST_ERROR)

    def test_15_ocean_timeout(self):
        with mock.patch.object(E.subprocess, "run", side_effect=E.subprocess.TimeoutExpired("ocean", 1)):
            self.assertFalse(E.run_ocean())
        self.assertIn("timed out", E.LAST_ERROR)

    def test_16_evaluate_mock_success_no_spectre(self):
        def fake_run():
            self.put_result(make_result())
            return True
        with mock.patch.object(E, "run_ocean", side_effect=fake_run):
            f, m = E.evaluate(VALID)
        self.assertAlmostEqual(f, 1/.1956, places=8)
        self.assertAlmostEqual(m["Power"], 110e-6)
        self.assertAlmostEqual(m["SR"], 118e6)

    def test_17_evaluate_mock_failure(self):
        with mock.patch.object(E, "run_ocean", return_value=False):
            f, m = E.evaluate(VALID)
        self.assertEqual((f, m), (-1, None))

    def test_18_rs_reproducible_and_inbounds(self):
        a = RS.sample_candidates(11, 10)
        b = RS.sample_candidates(11, 10)
        c = RS.sample_candidates(12, 10)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(len(a), 11)
        self.assertEqual(a[0], E.X_START)
        for x in a:
            self.assertEqual(E.validate_candidate(x), x)

    def test_19_rs_best_vs_candidate(self):
        row = RS.row_dict(0, VALID, 5.112, None, "start", "end", .9)
        self.assertEqual(row["Status"], "FEASIBLE")
        self.assertEqual(row["Objective Function"], 5.112)
        row2 = RS.row_dict(1, VALID, 0, None, "start", "end", .9)
        self.assertEqual(row2["Status"], "INFEASIBLE")

    def test_20_rs_fake_end_to_end_outputs(self):
        # Fake simulation: tests Excel, CSV, PNG, history and deterministic run,
        # without running Spectre or touching the team's original repository.
        def fake_evaluate(x, corner="tt", temp=27.0):
            self.put_result(make_result())
            m = E.read_result()
            m["Power"] = E.VDD * m["Itotal"]
            m["Area"] = E.gate_area(x)
            m["SR"] = min(m["SRrise"], m["SRfall"])
            return E.objective(m), m
        args = types.SimpleNamespace(run=True, seed=11, n_new=2, run_id=1,
                                     noise_nv=80.0, corner="tt", temp=27.0,
                                     out_root=self.tmp.name + "/outputs")
        with mock.patch.object(RS, "preflight", return_value=[]), \
             mock.patch.object(E, "evaluate", side_effect=fake_evaluate):
            directory = RS.run_search(args)
        self.assertTrue(os.path.exists(os.path.join(directory, "history.json")))
        with open(os.path.join(directory, "history.json")) as f:
            h = json.load(f)
        self.assertEqual(len(h), 3)
        self.assertTrue(all(v["fom"] > 0 for v in h))
        files = os.listdir(directory)
        self.assertTrue(any(v.endswith("_full.csv") for v in files))
        self.assertTrue(any(v.endswith("_best.csv") for v in files))
        if importlib.util.find_spec("matplotlib"):
            self.assertTrue(any(v.endswith("_convergence.png") for v in files))
        if importlib.util.find_spec("pandas") and importlib.util.find_spec("openpyxl"):
            self.assertTrue(any(v.endswith("_full.xlsx") for v in files))
            self.assertTrue(any(v.endswith("_best.xlsx") for v in files))
        with open(os.path.join(directory, "run_metadata.json")) as f:
            meta = json.load(f)
        self.assertEqual(meta["total_evaluations"], 3)
        self.assertEqual(meta["noise_limit_nV_sqrtHz"], 80)


if __name__ == "__main__":
    unittest.main()
