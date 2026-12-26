"""Legacy 266 nm adapter for reverse air/silica exports."""
import math
from checks import Evidence, need, real, parse
from surface import audit_surface
from trace import trace_bundle


def close(a, b):
    return math.isclose(real(a), real(b), abs_tol=1e-10, rel_tol=1e-10)


def compare_model(raw, design, angles):
    # This is a deliberately narrow consistency check, not an arbitrary ZMX reader.
    txt = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    hdr, faces = {}, []
    row = hdr
    for line in txt.splitlines():
        parts = line.split()
        if not parts:
            continue
        k, v = parts[0], parts[1:]
        if k == "SURF":
            need(int(v[0]) == len(faces), "Nonsequential SURF numbers")
            row = {}
            faces.append(row)
        if k in ("WAVM", "PARM"):
            k, v = k + v[0], v[1:]
        row[k] = v
    need(hdr["MODE"][0] == "SEQ" and hdr["UNIT"][0] == "MM" and hdr["FTYP"][0] == "0"
         and int(hdr["FTYP"][3]) == 1 and close(hdr["WAVM1"][0], 0.266)
         and int(hdr["FTYP"][2]) == len(angles) == len(hdr["YFLN"])
         and all(close(a, b) for a, b in zip(angles, hdr["YFLN"]))
         and close(hdr["ENPD"][0], design["pupil"]*2), "ZMX mode, units, field, wavelength or pupil mismatch")
    for key in ("XFLN", "VDXN", "VDYN", "VCXN", "VCYN", "VANN"):
        need(len(hdr[key]) == len(angles) and all(real(x) == 0 for x in hdr[key]), "Unexpected field/vignetting setting")
    need(len(faces) == len(design["surfaces"])+3 and "STOP" in faces[1]
         and close(faces[1]["DISZ"][0], design["gap"]) and close(faces[-1]["CURV"][0], 0),
         "Geometry outside supported reverse profile")
    ss = []
    for i, s in enumerate(design["surfaces"]):
        face = faces[i+2]
        need(face["TYPE"][0] in ("STANDARD", "EVENASPH")
             and close(face["CURV"][0], s["c"]) and close(face["DISZ"][0], s["t"])
             and close(face.get("CONI", [0])[0], s["k"]) and close(face["DIAM"][0], s["sd"])
             and close(face["CLAP"][0], 0) and close(face["CLAP"][1], s["sd"])
             and close(face["MEMA"][0], s["mech"]) and s["mech"] >= s["sd"]
             and face.get("GLAS", ["AIR"])[0] == ("F_SILICA" if i % 2 == 0 else "AIR"),
             "Geometry/material mismatch at S%d" % (i+1))
        need(len(s["a"]) == 5 and all(close(face.get("PARM%d" % j, [0])[0], v)
             for j, v in enumerate([0]+s["a"]+[0,0], 1)), "Even asphere mismatch at S%d" % (i+1))
        ss.append(dict(radius_mm=1/s["c"] if s["c"] else None, semi_mm=s["sd"],
                       conic=s["k"], even_mm=s["a"], thickness_mm=s["t"],
                       n_after=design["n"] if i % 2 == 0 else 1.0))
    return ss


def field_index(rows, count):
    table = list(rows)
    need([int(row["field"]) for row in table] == list(range(1, count+1)), "Missing, reordered or duplicate field")
    return table


def native_grid(rows, fields):
    seen = set()
    errors = vig = 0
    edge = [[] for _ in fields]
    for row in rows:
        idx = int(row["field"])-1
        need(0 <= idx < len(fields), "Unexpected field in native rays")
        x, y = real(row["px"]), real(row["py"])
        ring = round(math.hypot(x,y)*12)
        j = round(math.degrees(math.atan2(y,x))/5) % 72 if ring else 0
        a = math.radians(j*5)
        key = idx, ring, j
        need(0 <= ring <= 12 and close(x, ring*math.cos(a)/12) and close(y, ring*math.sin(a)/12)
             and key not in seen, "Missing or duplicate pupil coordinate")
        seen.add(key)
        err, vign = int(row["error"]), int(row["vig"])
        errors += int(err != 0)
        vig += int(vign != 0)
        if not err and not vign:
            l, m, n = [real(row[k]) for k in "lmn"]
            need(close(l*l+m*m+n*n, 1) and n > 0, "Invalid direction")
            need(close(row["z"], 0), "Unexpected plane intercept")
            real(row["x"])
            real(row["y"])
            if ring == 12:
                edge[idx].append(math.hypot(l,m))
            if ring == 0:
                need(close(row["y"], fields[idx]["chief_height_mm"]), "Chief intercept disagrees")
    need(len(seen) == len(fields)*865, "Incomplete real-ray grid")
    return dict(count=len(seen), errors=errors, vignetted=vig,
                sampled_axis_na_min=None if errors or vig else min(map(min, edge)))


def review_duv(root, branch, na_min, field_diameter_mm, wd_min_mm, rms_limit_nm):
    e = Evidence(root, branch)
    d = parse(e.read("design.json"))
    fractions = d["normalized_fields"]
    need(fractions == [i/8 for i in range(9)] and 2 <= len(d["surfaces"]) <= 32
         and len(d["surfaces"]) % 2 == 0 and d["fieldtan"] > 0, "Expected reverse 9-field air/silica export")
    angles = [math.degrees(math.atan(real(h)*d["fieldtan"])) for h in fractions]
    # Prefer neutral names. Keep the original fixed filenames for legacy exports.
    try:
        zmx = e.read("reverse.zmx")
        stem = "reverse"
    except FileNotFoundError:
        stem = "DUV266_reverse"
        zmx = e.read(stem + ".zmx")
    ss = compare_model(zmx, d, angles)
    same_bytes = e.read(stem + ".zos") == zmx
    fields = field_index(e.rows("fields.csv"), len(angles))
    waves = field_index(e.rows("native/wavefront.csv"), len(angles))
    for a, f, w in zip(angles, fields, waves):
        need(close(a, f["alpha_deg"]) and close(a, w["deg"]) and close(f["chief_height_mm"], w["chief_mm"])
             and close(w["Hy"], a/angles[-1]), "Field mapping mismatch")
    raw = native_grid(e.rows("native/rays.csv"), fields)
    geo = list(e.rows("geometry.csv"))
    need(len(geo) == len(ss), "Incomplete geometry")
    for i, (s, g) in enumerate(zip(ss, geo)):
        need(g["face"] == "S%d" % (i+1) and close(s["semi_mm"], g["clear_r_mm"])
             and close(s["semi_mm"]-real(g["beam_r_mm"]), g["margin_mm"])
             and g["next_is"] == ("sample" if i+1 == len(ss) else ("air" if i % 2 else "glass")),
             "Inconsistent geometry table")
    checks = []
    def check(ok, label):
        if not ok:
            checks.append(label)

    check(same_bytes, "review_ZOS_ZMX_equivalence")
    check(not raw["errors"] and not raw["vignetted"] and all(
        int(f["ZOS_real_count"]) == 865 and not int(f["ZOS_error"]) and not int(f["ZOS_vignetted"])
        and int(f["dense_count"]) == int(f["dense_passed"]) > 0 for f in fields), "invalid_or_vignetted_rays")
    geometry = {kind+"_min_mm": min(real(g["min_to_next_mm"]) for g in geo if g["next_is"] == kind)
                for kind in ("glass","air","sample") if any(g["next_is"] == kind for g in geo)}
    geometry.update(min_clear_margin_mm=min(real(g["margin_mm"]) for g in geo), wd_mm=ss[-1]["thickness_mm"])
    check(min(geometry.values()) > 0, "clearance_or_overlap")
    check(geometry["wd_mm"] >= wd_min_mm, "vertex_WD")
    measured = {k:min(real(f[k]) for f in fields) for k in ("min_NA_axis","min_NA_chief")}
    check(all(na_min <= val <= 1 for val in measured.values()) and
          raw["sampled_axis_na_min"] is not None and raw["sampled_axis_na_min"] >= na_min, "NA")
    measured.update(chief_edge_mm=real(fields[-1]["chief_height_mm"]),
                    reference_edge_mm=real(fields[-1]["reference_y_mm"]),
                    efl_mm=real(waves[0]["EFL_mm"]),
                    max_abs_distortion_pct=max(abs(real(f["distortion_pct"])) for f in fields))
    check(min(measured["chief_edge_mm"], measured["reference_edge_mm"]) >= field_diameter_mm/2, "field_coverage")
    wf = {}
    for k in ("RWCE20_nm","RWRE80_nm","RWCH12_nm"):
        vals = [real(w[k]) for w in waves]
        need(min(vals) >= 0, "Negative RMS")
        wf[k] = dict(worst=max(vals), field=vals.index(max(vals))+1)
        check(max(vals) <= rms_limit_nm, k)
    wf["max_abs_RWCE20_minus_12_nm"] = max(abs(real(w["RWCE20_nm"])-real(w["RWCE12_nm"])) for w in waves)
    psf = list(e.rows("native/convergence.csv"))
    fine = [p for p in psf if int(p["pupil"]) == 256 and int(p["image"]) == 256]
    grid = [(int(p["field"]),int(p["pupil"]),int(p["image"])) for p in psf]
    need(sorted(grid) == [(f,p,q) for f in (1,5,9) for p,q in ((64,128),(128,128),(128,256),(256,256))],
         "Missing or duplicate diffraction checkpoints")
    diffraction = dict(fields=[1,5,9], min_Strehl_PSF128=min(real(p["Strehl_PSF_128"]) for p in fine),
                       min_TS_object_2000_lp_mm=min(real(p[k]) for p in fine for k in ("T_2000","S_2000")),
                       max_abs_MTF_delta_to_256=max(real(p["max_abs_delta_0_5000_vs_256"]) for p in psf),
                       max_abs_MTF_delta_128_to_256_fixed_image=max(real(p["max_abs_delta_0_5000_vs_256"])
                           for p in psf if int(p["pupil"]) == 128 and int(p["image"]) == 256))
    check(0 <= diffraction["min_Strehl_PSF128"] <= 1.001 and 0 <= diffraction["min_TS_object_2000_lp_mm"] <= 1,
          "diffraction_out_of_range")
    cross = trace_bundle(ss, d["pupil"], d["gap"], angles, rings=6, azimuths=24)
    rows = cross.pop("fields")
    check(cross["status"] == "ok", "independent_trace")
    if cross["status"] == "ok":
        delta = {k: max(abs(v[k]-real(f[k])) for v, f in zip(rows,fields))
                 for k in ("chief_height_mm","min_NA_axis","min_NA_chief")}
        cross["max_abs_difference_vs_fields"] = delta
        check(delta["chief_height_mm"] < 1e-7 and max(delta.values()) < 1e-5, "review_cross_engine_difference")
        check(min(min(v["min_NA_axis"],v["min_NA_chief"]) for v in rows) >= na_min, "independent_NA")
    surfaces = []
    for i, s in enumerate(ss, 1):
        result = audit_surface(**{k:s[k] for k in ("radius_mm","semi_mm","conic","even_mm")})
        check(result["status"] == "ok", "S%d_surface" % i)
        surfaces.append(dict(face="S%d" % i, **{k:result.get(k) for k in
            ("status","bfs_pv_um","max_tangent_deg","max_normal_departure_mrad")}))
    evidence = e.record()
    check(evidence["state"] == "matched", "evidence_"+evidence["state"])
    return dict(status="review" if checks else "within_checked_limits", alerts=checks, evidence=evidence,
                fields=len(fields), identical_zos_zmx_bytes=same_bytes, real_rays=raw,
                wavefront=wf, measurements=measured, geometry=geometry,
                diffraction=diffraction, independent_geometry=cross, surfaces=surfaces,
                scope="Archive + fresh independent geometric sample only. Common plane depends on export provenance. RWCH is a separate reference screen. No new native run or manufacturing verdict.")
