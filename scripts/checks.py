"""Deterministic checks for Rayloom. No file writes, GUI or project imports."""
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import stat


def need(condition, message):
    if not condition:
        raise ValueError(message)


def real(value):
    need(type(value) in (float, int, str), "Number required")
    x = float(value)
    need(math.isfinite(x), "Non-finite measurement")
    return x


def preflight(wavelength_nm, object_na, field_diameter_mm, wd_mm,
              efl_mm, tube_mm, n_object=1.0):
    need(object_na < n_object, "Require 0 < NA < n for a finite acceptance angle")
    u = math.asin(object_na / n_object)
    m = tube_mm / efl_mm
    return dict(scope="ideal_reference_only", object_half_angle_deg=math.degrees(u),
                edge_height_mm=field_diameter_mm / 2, ideal_abs_magnification=m,
                ideal_image_diameter_mm=field_diameter_mm * m,
                air_sine_pupil_estimate_mm=2 * efl_mm * object_na,
                air_reverse_field_seed_deg=math.degrees(math.atan(field_diameter_mm / (2 * efl_mm))),
                axial_cone_diameter_at_vertex_plane_mm=2 * wd_mm * math.tan(u),
                lambda_over_14_nm=wavelength_nm / 14,
                incoherent_object_cutoff_lp_mm=2e6 * object_na / wavelength_nm,
                incoherent_image_cutoff_lp_mm=2e6 * object_na / (wavelength_nm * m),
                caution="Ideal tube in air. Cone footprint excludes off-axis shifts and surface sag. No defect claim.")


def darkfield_clearance(profile, angle_deg, divergence_deg, travel_mm, scan_radius_mm,
                        beam_radius_mm, reserve_mm, max_collection_deg=None):
    low = angle_deg - divergence_deg
    need(low > 0 and angle_deg + divergence_deg < 90, "Require a cone inside (0,90) deg")
    a = math.radians(low)
    margin = []
    for pt in profile:
        z, r = pt["z_mm"] - travel_mm, pt["r_mm"] + scan_radius_mm
        need(z > 0, "Travel reaches the sample plane")
        margin.append(z * math.sin(a) - r * math.cos(a) - beam_radius_mm - reserve_mm)
    i = min(range(len(margin)), key=margin.__getitem__)
    gap = low - max_collection_deg if max_collection_deg is not None else None
    return dict(scope="external illumination, meridional geometric screen", min_margin_mm=margin[i],
                limiting_point_zero_based=i, limiting_input=profile[i], clears_profile=margin[i] > 0,
                minimum_incidence_deg=low, angular_gap_deg=gap,
                separated_from_collection=None if gap is None else gap > 0,
                caution="Only supplied profile and beam envelope. No scattering, background or 3D validation.")


def wilson(passed, trials):
    need(0 <= passed <= trials and trials > 0, "Require 0 <= passed <= trials and trials > 0")
    z = 1.959963984540054
    p = passed / trials
    d = 1 + z*z/trials
    mid = (p + z*z/(2*trials)) / d
    h = z * math.sqrt((p*(1-p) + z*z/(4*trials))/trials) / d
    return dict(trials=trials, passed=passed, fraction=p,
                wilson95=[0.0 if passed == 0 else mid-h, 1.0 if passed == trials else mid+h])


def unique(items):
    obj = dict(items)
    need(len(obj) == len(items), "Duplicate JSON member")
    return obj


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: need(False, "Invalid JSON number"))


class Evidence:
    """One invocation, one local project. Refuse reparse points and path traversal."""
    def __init__(self, root, branch="."):
        need(root is not None, "Start with --project for evidence access")
        self.root = root
        self.prefix = "" if branch == "." else branch + "/"
        self.used = {}
        self.lock = {}
        self.bytes_read = 0
        if (root / "monitor.lock.json").exists():
            manifest = parse(self.read("monitor.lock.json", base=True, track=False))
            self.lock = manifest["files"]
            need(isinstance(self.lock, dict) and 0 < len(self.lock) <= 5000, "Invalid lock file")

    def read(self, name, base=False, track=True):
        key = name if base else self.prefix + name
        need(isinstance(key, str) and len(key) <= 512 and not re.search(r'[\\:*?"<>|\x00-\x1f]', key), "Invalid evidence path")
        path = self.root
        for item in key.split("/"):
            need(item and item == item.rstrip(". ") and item not in (".", "..") and
                 not re.match(r"(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", item), "Unsafe path component")
            path /= item
            st = path.lstat()
            need(not stat.S_ISLNK(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & 1024),
                 "Links and reparse points are not evidence files")
        path.resolve(strict=True).relative_to(self.root)
        need(stat.S_ISREG(st.st_mode) and st.st_size <= 32*1024**2, "Expected regular file <= 32 MiB")
        self.bytes_read += st.st_size
        need(self.bytes_read <= 512*1024**2, "Evidence exceeds 512 MiB per call")
        data = path.read_bytes()
        if track:
            self.used[key] = hashlib.sha256(data).hexdigest()
        return data

    def rows(self, name):
        need(name.lower().endswith(".csv"), "Expected a CSV file")
        reader = csv.DictReader(io.StringIO(self.read(name).decode("utf-8-sig"), newline=""), strict=True)
        cols = reader.fieldnames
        need(cols and all(cols) and len(cols) == len(set(cols)), "Bad CSV header")
        count = 0
        for row in reader:
            count += 1
            need(None not in row and None not in row.values(), "Incomplete or ragged CSV")
            yield row
        need(count, "Empty table")

    def record(self):
        unlisted = [key for key in self.used if key not in self.lock]
        changed = [key for key, val in self.used.items() if key in self.lock and val != self.lock[key]]
        state = "changed" if changed else ("unverified" if unlisted else "matched")
        return dict(state=state, unlisted=unlisted, changed=changed, sha256=self.used)


def integrity(root):
    e = Evidence(root)
    need(e.lock, "No monitor.lock.json")
    missing, changed = [], []
    for name, digest in e.lock.items():
        need(isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest), "Invalid stored hash")
        try:
            e.read(name)
        except FileNotFoundError:
            missing.append(name)
            continue
        if e.used[name] != digest:
            changed.append(name)
    return dict(status="review" if missing or changed else "matched",
                listed=len(e.lock), matched=len(e.used)-len(changed),
                missing_count=len(missing), changed_count=len(changed),
                missing=missing[:30], changed=changed[:30],
                scope="Only listed files versus local manifest. No signature or performance verdict.")


def flag(s):
    x = s.strip().lower()
    need(x in ("true", "false", "1", "0"), "Invalid pass flag")
    return x in ("true", "1")


def sensitivity(root, branch, table, expected_terms, rms_limit_nm, top=5):
    e = Evidence(root, branch)
    by_term = {}
    for row in e.rows(table):
        key, unit = row["parameter"].strip(), row["unit"].strip()
        half = real(row["half_range"])
        need(key and key not in by_term and unit and half > 0, "Bad term, unit or tolerance")
        result = dict(parameter=key, unit=unit, half_range=half)
        for prefix, tag in (("", "fixed"), ("comp_", "compensated")):
            pair = [real(row[prefix+"max_nm_"+side]) for side in ("plus","minus")]
            worst = max(pair)
            need(min(pair) >= 0, "Negative wavefront")
            if prefix+"worst_nm" in row:
                need(math.isclose(worst, real(row[prefix+"worst_nm"]), abs_tol=1e-8), "Inconsistent worst case")
            result[tag+"_nm"] = worst
            result[tag+"_side"] = "plus" if pair[0] >= pair[1] else "minus"
        result["reduction_nm"] = result["fixed_nm"]-result["compensated_nm"]
        by_term[key] = result
    need(len(by_term) == expected_terms, "Unexpected number of sensitivity terms")
    metrics = {}
    for tag in ("fixed","compensated"):
        ranked = sorted(by_term.values(), key=lambda r:-r[tag+"_nm"])
        metrics[tag] = dict(top=ranked[:top], exceedances=sum(r[tag+"_nm"] > rms_limit_nm for r in ranked))
    return dict(evidence=e.record(), terms=len(by_term), **metrics,
                scope="One-at-a-time endpoints at given half-ranges. Not derivatives or a joint tolerance prediction.")


def paired_trials(root, branch, scenarios, expected_trials, id_column="id", joint_column=None):
    e = Evidence(root, branch)
    names, byfile, counts = set(), {}, {}
    for s in scenarios:
        need(s["label"] not in names, "Duplicate scenario label")
        names.add(s["label"])
        byfile.setdefault(s["csv"], []).append(s)
    if joint_column is not None:
        need(len(byfile) == 1, "Joint flags require a common CSV")
    for filename, group in byfile.items():
        need(len(set(s["column"] for s in group)) == len(group), "Repeated pass column")
        ids = set()
        for row in e.rows(filename):
            sid = row[id_column].strip()
            need(sid and sid not in ids, "Duplicate or empty sample id")
            ids.add(sid)
            flags = [flag(row[s["column"]]) for s in group]
            for value, s in zip(flags, group):
                hits = counts.setdefault(s["label"], set())
                if value:
                    hits.add(sid)
            if joint_column is not None:
                need(all(flags) == flag(row[joint_column]), "Joint flag disagrees with sample intersection")
        need(len(ids) == expected_trials, "Sample count mismatch")
        if filename == next(iter(byfile)):
            expected = ids
        else:
            need(expected == ids, "Sample IDs differ between scenarios")
    base = counts[scenarios[0]["label"]]
    evidence = e.record()
    return dict(evidence=evidence, scenarios={
        k: dict(**wilson(len(v), len(expected)), gained_vs_first=len(v-base), lost_vs_first=len(base-v))
        for k, v in counts.items()}, intersection=wilson(len(set.intersection(*counts.values())), len(expected)),
        scope="Conditional on supplied pass flags, matched IDs and identical underlying draws. Wilson assumes independent trials. No production claim.")
