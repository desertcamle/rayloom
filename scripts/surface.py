"""Geometry of an unnormalised even asphere. Pure Python 3.8+, all inputs in mm."""
import math


def _number(value, name):
    if type(value) not in (float, int):
        raise ValueError(name + " must be a finite number")
    try:
        value = float(value)
    except OverflowError:
        raise ValueError(name + " is outside floating-point range") from None
    if not math.isfinite(value):
        raise ValueError(name + " must be a finite number")
    return value


def _shape(c, k, coeff, r):
    t = c * r
    u = math.sqrt(1.0 - (1.0 + k) * t * t)
    # z = base + r^4 P(r^2), and the analytic derivative dz/dr.
    p = dp = 0.0
    for j in reversed(range(len(coeff))):
        p = p * r * r + coeff[j]
        dp = dp * r * r + (4 + 2*j) * coeff[j]
    return t * r / (1.0 + u) + r**4 * p, t / u + r**3 * dp


def _best_fit(nodes, a):
    """Search signed, dimensionless sphere curvature x = a / R.

    Eliminate piston at each x. Minimise weighted axial SSE, looking for
    negative-to-positive zero crossings of its derivative on a coarse grid.
    """
    total = math.fsum(w for r, z, p, w in nodes)

    def score(x):
        terms = []
        for r, z, p, w in nodes:
            t = x * (r / a)
            u = math.sqrt(1.0 - t*t)
            e = z - r*t/(1.0 + u)
            ds_dx = r * (r/a) / (u*(1.0 + u))
            terms.append((e, w, ds_dx))
        offset = math.fsum(w*e for e, w, d in terms) / total
        sse = math.fsum(w*(e-offset)**2 for e, w, d in terms) / total
        grad = math.fsum(w*(offset-e)*d for e, w, d in terms) / total
        return sse, offset, grad

    bound = 0.999999
    grid = [bound*math.sin(math.pi*i/32) for i in range(-16, 17)]
    coarse = [(score(x), x) for x in grid]
    candidates = coarse.copy()
    for ((_, _, g0), lo), ((_, _, g1), hi) in zip(coarse, coarse[1:]):
        if not (g0 < 0.0 < g1):
            continue
        for _ in range(56):
            mid = (lo + hi) / 2.0
            if mid == lo or mid == hi:
                break
            if score(mid)[2] < 0.0:
                lo = mid
            else:
                hi = mid
        x = (lo + hi) / 2.0
        candidates.append((score(x), x))
    (mse, offset, _), x = min(candidates, key=lambda item: item[0][0])
    return x / a, offset, math.sqrt(mse), abs(x) >= bound


def _measure(c, k, coeff, a, n):
    # Projected-area weighting 2r dr/a² = sin(2 theta) dtheta.
    # Clustering towards the edge captures rapid changes in steep surfaces.
    nodes = []
    for i in range(n):
        theta = (math.pi / 2) * i/(n-1)
        r = a if i == n-1 else a * math.sin(theta)
        w = 0.0 if i in (0, n-1) else (4 if i % 2 else 2) * math.sin(2*theta)
        z, p = _shape(c, k, coeff, r)
        nodes.append((r, z, p, w))
    if not any(coeff) and (k == 0 or c == 0):
        fit, offset, rms, limited = c, 0.0, 0.0, False
    else:
        fit, offset, rms, limited = _best_fit(nodes, a)
    departures = []
    peak_slope = peak_angle = 0.0
    for r, z, p, _ in nodes:
        sphere, sp = _shape(fit, 0.0, (), r)
        departures.append(z - sphere - offset)
        peak_slope = max(peak_slope, abs(p-sp))
        peak_angle = max(peak_angle, abs(math.atan(p) - math.atan(sp)))
    steep_r, _, steep, _ = max(nodes, key=lambda node: abs(node[2]))
    return {
        "status": "fit_at_bound" if limited else "ok",
        "edge_sag_mm": nodes[-1][1],
        "min_sag_mm": min(node[1] for node in nodes),
        "max_sag_mm": max(node[1] for node in nodes),
        "max_tangent_deg": math.degrees(math.atan(abs(steep))),
        "max_tangent_at_mm": steep_r,
        "bfs_radius_mm": 1.0/fit if fit else None,
        "bfs_piston_mm": offset,
        "bfs_pv_um": 1000.0*(max(departures) - min(departures)),
        "bfs_rms_um": 1000.0*rms,
        "max_slope_departure_um_per_mm": 1000.0*peak_slope,
        "max_normal_departure_mrad": 1000.0*peak_angle,
    }


def audit_surface(radius_mm, semi_mm, conic=0.0, even_mm=None, samples=257):
    """Return sampled profile and best fit sphere metrics. See references/surface.md."""
    radius = None if radius_mm is None else _number(radius_mm, "radius_mm")
    a = _number(semi_mm, "semi_mm")
    k = _number(conic, "conic")
    if radius == 0 or a <= 0:
        raise ValueError("Use nonzero radius_mm (null for a plane) and positive semi_mm")
    if even_mm is None:
        even_mm = []
    if not isinstance(even_mm, (list, tuple)) or len(even_mm) > 16:
        raise ValueError("even_mm must be an array of at most 16 coefficients A4..A34")
    coeff = [_number(v, "even_mm coefficient") for v in even_mm]
    if type(samples) is not int or not 33 <= samples <= 2049 or samples % 2 == 0:
        raise ValueError("samples must be an odd integer from 33 through 2049")
    c = 0.0 if radius is None else 1.0/radius
    t = c * a
    disc = 1.0 - (1.0 + k) * t * t
    if not math.isfinite(disc):
        raise ValueError("Conic calculation outside floating-point range")
    result = {"semi_mm": a, "min_radicand": min(1.0, disc),
              "scope": "sampled_geometry_only"}
    # 1/R and multiplication by R can leave several ulps even at a hemisphere.
    if disc <= 2e-15:
        result["status"] = "outside_real_domain" if disc < -2e-15 else "vertical_edge"
        return result
    try:
        coarse = _measure(c, k, coeff, a, samples)
        fine = _measure(c, k, coeff, a, 2*samples-1)
    except ArithmeticError:
        raise ValueError("Profile outside floating-point range") from None
    for row in (coarse, fine):
        if any(isinstance(v, float) and not math.isfinite(v) for v in row.values()):
            raise ValueError("Profile outside floating-point range")
    keys = ("max_tangent_deg", "bfs_pv_um", "bfs_rms_um",
            "max_slope_departure_um_per_mm", "max_normal_departure_mrad")
    result.update(fine)
    result["convergence"] = {
        "samples": [samples, 2*samples-1],
        "coarse_status": coarse["status"],
        "abs_delta": {key: abs(fine[key]-coarse[key]) for key in keys},
    }
    return result
