"""Rotationally symmetric, monochromatic geometric tracer. All lengths in mm."""

from collections import Counter
from math import cos, fsum, hypot, isfinite, pi, radians, sin, sqrt


class _Miss(Exception):
    """First failure of a single ray."""


def _number(x):
    if type(x) not in (float, int) or not isfinite(x):
        raise ValueError("Expected a finite number")
    return float(x)


def _prepare(surfaces, n_in):
    if not 1 <= len(surfaces) <= 64:
        raise ValueError("Expected 1 to 64 surfaces")
    n = _number(n_in)
    if n <= 0:
        raise ValueError("n_in must be positive")
    prepared = []
    for i, s in enumerate(surfaces, 1):
        radius = s["radius_mm"]
        if radius == 0:
            raise ValueError("Use null for a plane base, not zero radius")
        c = 0.0 if radius is None else 1.0 / _number(radius)
        a = _number(s["semi_mm"])
        t = _number(s["thickness_mm"])
        k = _number(s.get("conic", 0))
        n_out = _number(s["n_after"])
        coeffs = s.get("even_mm", [])
        if a <= 0 or t < 0 or n_out <= 0 or len(coeffs) > 16:
            raise ValueError("Invalid semi-diameter, thickness, index or order at S%d" % i)
        b = (1 + k) * c * c
        if not isfinite(b) or not isfinite(a*a) or b*a*a >= 1:
            raise ValueError("Conic undefined or vertical within aperture at S%d" % i)
        prepared.append((i, a, t, n/n_out, c, b, tuple(_number(v) for v in reversed(coeffs))))
        n = n_out
    return prepared, n


def _intersect(x, y, z, u, v, w, a, c, b, poly):
    # Limit forward propagation to the clear-aperture cylinder. Keeping
    # the vertex-plane guess inside it also avoids invalid square roots.
    speed2 = u*u + v*v
    q = x*u + y*v
    offset = x*x + y*y - a*a
    lo, hi = 0.0, float("inf")
    if speed2 == 0:
        if offset > 1e-12 * a*a:
            raise _Miss("clip")
    else:
        disc = q*q - speed2*offset
        if disc < -1e-13 * speed2*a*a:
            raise _Miss("clip")
        half = sqrt(max(0.0, disc))
        lo = max(0.0, (-q-half)/speed2)
        hi = (-q+half)/speed2
        if hi < lo - 1e-11:
            raise _Miss("clip")
    d = min(max(-z/w, lo), hi)
    for _ in range(24):
        X, Y = x + u*d, y + v*d
        p = X*X + Y*Y
        h = 1 - b*p
        if h <= 0:
            raise _Miss("sag_domain")
        root = sqrt(h)
        # Horner evaluation of P(p) and P'(p), sag departure = p^2 P(p).
        P = D = 0.0
        for coeff in poly:
            D, P = D*p + P, P*p + coeff
        sag = c*p/(1+root) + p*p*P
        gradient = c/root + 2*p*(2*P+p*D)
        err = z + w*d - sag
        nx, ny = -X*gradient, -Y*gradient
        derivative = w + nx*u + ny*v
        if not isfinite(err) or not isfinite(derivative):
            raise _Miss("nonfinite")
        if derivative <= 1e-12:
            raise _Miss("grazing_or_backface")
        if abs(err) <= 1e-12:
            if d < -1e-11:
                raise _Miss("backward")
            if hypot(X, Y) > a + 1e-10:
                raise _Miss("clip")
            return X, Y, sag, nx, ny, derivative
        step = d - err/derivative
        if step < lo and d == lo:
            raise _Miss("backward" if lo == 0 else "clip")
        if step > hi and d == hi:
            raise _Miss("clip")
        d = max(lo, min(step, hi))
    raise _Miss("newton_limit")


def _ray(x, y, gap, v, w, prepared):
    u, z = 0.0, -gap
    try:
        for i, a, t, eta, c, b, poly in prepared:
            x, y, sag, nx, ny, dot = _intersect(x, y, z, u, v, w, a, c, b, poly)
            z = sag - t
            normal = hypot(nx, ny, 1.0)
            ci = min(1.0, dot/normal)
            ct2 = 1.0 - eta*eta*(1.0-ci*ci)
            if ct2 < -1e-14:
                raise _Miss("total_internal_reflection")
            g = (sqrt(max(0.0, ct2))-eta*ci)/normal
            u, v, w = eta*u + g*nx, eta*v + g*ny, eta*w + g
            norm = hypot(u, v, w)
            if not isfinite(norm) or norm == 0:
                raise _Miss("nonfinite")
            u, v, w = u/norm, v/norm, w/norm
            if w <= 1e-12:
                raise _Miss("nonforward")
        if z > 1e-11:
            raise _Miss("image_behind_ray")
        X, Y = x-u*z/w, y-v*z/w
        if not isfinite(X) or not isfinite(Y):
            raise _Miss("nonfinite")
        return X, Y, u, v, w
    except _Miss as exc:
        raise _Miss("S%d/%s" % (i, exc)) from None
    except (ArithmeticError, ValueError):
        raise _Miss("S%d/numerical" % i) from None


def _annuli(order):
    # Gauss-Legendre weights mapped from [-1,1] to pupil area fraction [0,1].
    nodes = []
    for i in range(order):
        x = cos(pi*(i + 0.75)/(order + 0.5))
        for _ in range(16):
            prev, p = 0.0, 1.0
            for j in range(1, order+1):
                prev, p = p, ((2*j-1)*x*p - (j-1)*prev)/j
            slope = order*(prev-x*p)/(1-x*x)
            delta = p/slope
            if abs(delta) < 1e-15:
                break
            x -= delta
        else:
            raise ArithmeticError("Pupil quadrature failed")
        nodes.append((sqrt((1+x)/2), 1/((1-x*x)*slope*slope)))
    return nodes


def trace_bundle(surfaces, pupil_radius_mm, stop_gap_mm, field_angles_deg,
                 n_in=1.0, rings=6, azimuths=24):
    """Trace from an unobscured entrance stop to one fixed plane. See references/trace.md."""
    prepared, n_out = _prepare(surfaces, n_in)
    pupil, gap = _number(pupil_radius_mm), _number(stop_gap_mm)
    if pupil <= 0 or gap < 0:
        raise ValueError("Expected positive pupil radius and nonnegative stop gap")
    if type(rings) is not int or type(azimuths) is not int or not (
            1 <= rings <= 64 and 4 <= azimuths <= 360 and 1 <= len(field_angles_deg) <= 41):
        raise ValueError("Expected 1–64 rings, 4–360 azimuths and 1–41 fields")
    count = 1 + (rings+1)*azimuths
    if count*len(field_angles_deg)*len(surfaces) > 2500000:
        raise ValueError("Over 2.5 million ray-surface pairs. Split the fields.")
    polar = [(cos(2*pi*j/azimuths), sin(2*pi*j/azimuths)) for j in range(azimuths)]
    annuli = _annuli(rings) + [(1.0, 0.0)]
    fields = []
    for angle in field_angles_deg:
        if abs(_number(angle)) >= 90:
            raise ValueError("Field angle must be inside (-90,90) degrees")
        v, w = sin(radians(angle)), cos(radians(angle))
        issues = Counter()
        chief = None
        spots, edge = [], []
        try:
            chief = _ray(0.0, 0.0, gap, v, w, prepared)
        except _Miss as exc:
            issues[str(exc)] += 1
        for rho, weight in annuli:
            radius = pupil*rho
            for vx, vy in polar:
                try:
                    out = _ray(radius*vx, radius*vy, gap, v, w, prepared)
                except _Miss as exc:
                    issues[str(exc)] += 1
                    continue
                if weight == 0:
                    edge.append(out[2:])
                else:
                    spots.append((out[0], out[1], weight))
        lost = sum(issues.values())
        clips = sum(n for key, n in issues.items() if key.endswith("/clip"))
        rms = axis = relative = None
        if not lost:
            area = fsum(q for x, y, q in spots)
            cx = fsum(x*q for x, y, q in spots)/area
            cy = fsum(y*q for x, y, q in spots)/area
            rms = 1e3 * sqrt(fsum(q*((x-cx)**2+(y-cy)**2) for x, y, q in spots)/area)
            a, b, c = chief[2:]
            axis = n_out * min(hypot(u, v) for u, v, w in edge)
            relative = n_out * min(hypot(v*c-w*b, w*a-u*c, u*b-v*a) for u, v, w in edge)
        fields.append(dict(field_deg=angle, rays=count, passed=count-lost, clipped=clips,
                           errors=lost-clips, issues=dict(issues), spot_rms_um=rms,
                           chief_height_mm=chief[1] if chief else None,
                           min_NA_axis=axis, min_NA_chief=relative))
    totals = {k: sum(f[k] for f in fields) for k in ("rays", "passed", "clipped", "errors")}
    return dict(status="ok" if totals["rays"] == totals["passed"] else "incomplete",
                fields=fields, rings=rings, azimuths=azimuths, n_out=n_out, **totals)
