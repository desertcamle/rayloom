"""Run with -I -B -S. Optional --project DIR checks a local file manifest. Never opens Zemax."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rayloom as r

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project")
args = parser.parse_args()
root = r.local(args.project)
M = r.via_mcp


class Core(unittest.TestCase):
    def test_protocol(self):
        s = r.Server(r.tools(None,None))
        def rpc(cmd, **params):
            return s.handle(dict(jsonrpc="2.0", id=3, method=cmd, params=params))
        self.assertIn("error",rpc("tools/list"))
        self.assertEqual(rpc("initialize", protocolVersion="2025-06-18", capabilities={},
                         clientInfo=dict(name="test",version="1"))["result"]["protocolVersion"], "2025-06-18")
        self.assertIsNone(s.handle(dict(jsonrpc="2.0", method="notifications/initialized")))
        self.assertEqual(rpc("ping")["result"],{})
        self.assertEqual(len(rpc("tools/list")["result"]["tools"]),5)
        self.assertIn("error",rpc("tools/call", name="zos_recheck"))
        self.assertTrue(rpc("tools/call", name="wilson",arguments={"trials":3,"passed":True})["result"]["isError"])

    def test_preflight(self):
        spec = dict(wavelength_nm=560, object_na=.4, field_diameter_mm=1, wd_mm=4, efl_mm=20, tube_mm=200)
        result = M("preflight", spec)
        self.assertEqual(result["lambda_over_14_nm"],40)
        self.assertEqual(result["ideal_image_diameter_mm"],10)
        with self.assertRaises(ValueError):
            M("preflight",dict(spec, object_na=1.1))

    def test_surface(self):
        self.assertEqual(M("audit_surface",dict(radius_mm=-20,semi_mm=3))["bfs_pv_um"],0)
        self.assertEqual(M("audit_surface",dict(radius_mm=2,semi_mm=3))["status"],"outside_real_domain")
        self.assertEqual(M("audit_surface",dict(radius_mm=3,semi_mm=3))["status"],"vertical_edge")

    def test_ray(self):
        face = dict(radius_mm=None, semi_mm=2, thickness_mm=1, n_after=1)
        spec = dict(pupil_radius_mm=1,stop_gap_mm=0,field_angles_deg=[10],surfaces=[face])
        result = M("trace_bundle",spec)["fields"][0]
        self.assertAlmostEqual(result["chief_height_mm"],math.tan(math.radians(10)))
        self.assertAlmostEqual(result["spot_rms_um"],1000/math.sqrt(2))
        clipped = M("trace_bundle",dict(spec,surfaces=[dict(face,semi_mm=.9)]))
        self.assertGreater(clipped["clipped"],0)
        self.assertIsNone(clipped["fields"][0]["spot_rms_um"])
        tir = M("trace_bundle",dict(spec,n_in=1.5,field_angles_deg=[60]))
        self.assertEqual(tir["errors"],tir["rays"])

    def test_clearance(self):
        spec = dict(profile=[dict(z_mm=3,r_mm=4)],angle_deg=61,divergence_deg=1,
                    travel_mm=0,scan_radius_mm=0,beam_radius_mm=.1,reserve_mm=.1)
        result = M("darkfield_clearance",spec)
        self.assertAlmostEqual(result["min_margin_mm"], 3*math.sqrt(3)/2 - 2.2)
        self.assertIsNone(result["angular_gap_deg"])
        self.assertFalse(M("darkfield_clearance",dict(spec,angle_deg=51))["clears_profile"])

    def test_wilson(self):
        self.assertEqual(M("wilson",dict(trials=10,passed=0))["wilson95"][0],0)
        with self.assertRaises(ValueError):
            M("wilson",dict(trials=10,passed=11))
        with self.assertRaises(ValueError):
            M("wilson",dict(trials=10,passed=10,unknown=1))

    def test_corrupt_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base/"item.csv"
            path.write_bytes(b"id,a,b,ok\n1,1,0,0\n2,1,1,1\n")
            lock = {"files":{"item.csv":hashlib.sha256(path.read_bytes()).hexdigest()}}
            (base/"monitor.lock.json").write_text(json.dumps(lock),encoding="utf8")
            spec = dict(branch=".", scenarios=[dict(label=x,csv="item.csv",column=x) for x in ("a","b")],
                        expected_trials=2, joint_column="ok")
            self.assertEqual(M("paired_trials",spec,base)["intersection"]["passed"],1)
            self.assertEqual(M("integrity",{},base)["matched"],1)
            for branch in ("..","C:","/","X/../","../x"):
                with self.assertRaises(ValueError):
                    M("paired_trials",dict(spec, branch=branch),base)
            for raw in (b"1,1,1,1\n1,1,1,1\n", b"1,1,0,1\n2,1,0,0\n",b"1,1,1,1\n",b"1,NaN,0,0\n2,1,1,1\n"):
                path.write_bytes(b"id,a,b,ok\n"+raw)
                with self.assertRaises(ValueError):
                    M("paired_trials",spec,base)
            self.assertEqual(M("integrity",{},base)["changed_count"],1)


    def test_sensitivity(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/"terms.csv").write_bytes(
                b"parameter,unit,half_range,max_nm_plus,max_nm_minus,comp_max_nm_plus,comp_max_nm_minus\n"
                b"term_a,mm,1,22,18,9,11\nterm_b,mm,1,10,17,8,6\n")
            spec = dict(branch=".",table="terms.csv",expected_terms=2,rms_limit_nm=20)
            result = M("sensitivity",spec,base)
            self.assertEqual(result["compensated"]["exceedances"],0)
            self.assertEqual(result["fixed"]["exceedances"],1)
            self.assertEqual(result["fixed"]["top"][0]["fixed_side"],"plus")
            self.assertEqual(result["compensated"]["top"][0]["compensated_side"],"minus")
            self.assertEqual(result["evidence"]["state"],"unverified")

    def test_legacy_adapter(self):
        self.assertNotIn("review_duv",r.tools(None,None))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assertIn("review_duv",r.tools(base,None))
            spec = dict(branch=".",na_min=.4,field_diameter_mm=1,wd_min_mm=4,rms_limit_nm=40)
            with self.assertRaisesRegex(ValueError,"design.json"):
                M("review_duv",spec,base)

    def test_native_requires_configuration(self):
        import subprocess
        import os
        env = os.environ.copy()
        env.pop("ZOS_ROOT",None)
        result = subprocess.run([sys.executable,"-I","-B","-S",str(r.HERE/"zos_probe.py"),
                                 "--model","dummy.zmx"],env=env,stdout=subprocess.PIPE)
        self.assertEqual(result.returncode,1)
        self.assertIn("ZOS_ROOT",json.loads(result.stdout)["error"])


if root is not None:
    class UserManifest(unittest.TestCase):
        def test_manifest(self):
            self.assertEqual(M("integrity",{},root)["status"],"matched")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]],verbosity=2)
