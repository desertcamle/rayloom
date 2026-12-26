"""Read a trusted self-contained OpticStudio model in a new standalone instance."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def local_path(value):
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith("\\\\"):
        raise ValueError("Use an absolute local drive path")
    path = path.resolve(strict=True)
    if path.drive.startswith("\\\\"):
        raise ValueError("Network files are unsupported")
    return path


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def load_api(directory):
    libraries = [directory / (name + ".dll")
                 for name in ("ZOSAPI_NetHelper", "ZOSAPI_Interfaces", "ZOSAPI")]
    for path in libraries:
        if not path.is_file():
            raise FileNotFoundError(str(path))
    import clr
    clr.AddReference(str(libraries[0]))
    import ZOSAPI_NetHelper
    if not ZOSAPI_NetHelper.ZOSAPI_Initializer.Initialize(str(directory)):
        raise RuntimeError("ZOS-API initialization failed")
    for path in libraries[1:]:
        clr.AddReference(str(path))
    import ZOSAPI
    return ZOSAPI


def capability_check(api, app, result):
    result["application"] = {
        "version": ".".join(str(getattr(app, "ZOS" + part + "Version"))
                            for part in ("Major", "Minor", "SP")),
        "license": str(app.LicenseStatus),
        "valid_for_api": bool(app.IsValidLicenseForAPI),
        "star_enabled": getattr(app, "IsSTARModuleEnabled", None),
        "mode": str(app.Mode),
    }
    if not app.IsValidLicenseForAPI:
        raise RuntimeError("License unavailable for ZOS-API")
    system = app.PrimarySystem
    result["initial_system"] = {"mode": str(system.Mode)}
    if system.Mode == api.SystemType.Sequential:
        result["initial_system"]["surface_count"] = system.LDE.NumberOfSurfaces
    # A blank editor check, independent of the subsequent lens measurement.
    secondary = None
    try:
        secondary = app.CreateNewSystem(api.SystemType.NonSequential)
        result["nsc_editor"] = {"mode": str(secondary.Mode),
                                "objects": secondary.NCE.NumberOfObjects}
    except Exception as exc:
        result["nsc_editor"] = {"unverified": str(exc)}
    finally:
        if secondary is not None:
            secondary.Close(False)
    return system


def trace(api, system, fields):
    import System
    grid = [(0., 0.)]
    for i in range(1, 13):
        for j in range(72):
            angle = math.tau * j / 72
            grid.append((i / 12 * math.cos(angle), i / 12 * math.sin(angle)))
    total = len(fields) * len(grid)
    tool = system.Tools.OpenBatchRayTrace()
    if tool is None:
        raise RuntimeError("Batch ray trace unavailable")
    try:
        data = tool.CreateNormUnpol(total, api.Tools.RayTrace.RaysType.Real,
                                    system.LDE.NumberOfSurfaces - 1)
        mode = getattr(api.Tools.RayTrace.OPDMode, "None")
        for row in fields:
            for px, py in grid:
                if not data.AddRay(1, row["Hx"], row["Hy"], px, py, mode):
                    raise RuntimeError("Ray submission rejected")
        tool.RunAndWaitForCompletion()
        if not data.StartReadingResults():
            raise RuntimeError("No batch ray results")
        slots = [System.Int32(0)] * 3 + [System.Double(0.)] * 11
        report = {"rays": total, "error": 0, "vig": 0, "nonfinite": 0}
        for i in range(total):
            reply = data.ReadNextResult(*slots)
            if not reply[0] or reply[1] != i + 1:
                raise RuntimeError("Ray results incomplete or out of order")
            row = fields[i // len(grid)]
            for key, flag in (("error", reply[2] != 0), ("vig", reply[3] != 0),
                              ("nonfinite", not all(map(math.isfinite, reply[4:10])))):
                row[key] = row.get(key, 0) + int(flag)
                report[key] += int(flag)
        return report
    finally:
        tool.Close()


def inspect(api, system, result):
    result["mode"] = str(system.Mode)
    result["system_status"] = str(system.GetCurrentStatus() or "").strip()
    if system.Mode != api.SystemType.Sequential:
        result["skipped"] = "Sequential system required for the field checks"
        return
    sd = system.SystemData
    f = sd.Fields
    wl = sd.Wavelengths
    wavelengths = [1000. * wl.GetWavelength(i + 1).Wavelength
                   for i in range(wl.NumberOfWavelengths)]
    fields = []
    for i in range(1, f.NumberOfFields + 1):
        v = f.GetField(i)
        fields.append(dict(field=i, x=v.X, y=v.Y, ignored=bool(v.Ignore),
                           vignette=[v.VDX, v.VDY, v.VCX, v.VCY, v.VAN]))
    result.update(surface_count=system.LDE.NumberOfSurfaces,
                  configuration_count=system.MCE.NumberOfConfigurations,
                  lens_units=str(sd.Units.LensUnits),
                  aperture_type=str(sd.Aperture.ApertureType),
                  aperture_value=sd.Aperture.ApertureValue,
                  field_type=str(f.GetFieldType()), normalization=str(f.Normalization),
                  wavelengths_nm=wavelengths, fields=fields)
    if result["system_status"]:
        raise RuntimeError("Resolve OpticStudio system status before measuring")
    if (len(wavelengths) != 1 or not fields or result["configuration_count"] != 1
            or sd.Aperture.AFocalImageSpace or result["field_type"] not in
            ("Angle", "ObjectHeight", "ParaxialImageHeight", "RealImageHeight")
            or result["normalization"] not in ("Radial", "Rectangular")
            or any(v["ignored"] or any(v["vignette"]) for v in fields)):
        result["skipped"] = "Unsupported field, wavelength, configuration or pupil settings"
        return
    if result["normalization"] == "Radial":
        sx = sy = max(math.hypot(v["x"], v["y"]) for v in fields)
    else:
        sx, sy = (max(abs(v[k]) for v in fields) for k in ("x", "y"))
    for row in fields:
        row.update(Hx=row["x"] / (sx or 1.), Hy=row["y"] / (sy or 1.))
    result["real_unpolarized"] = trace(api, system, fields)
    if any(result["real_unpolarized"][k] for k in ("error", "vig", "nonfinite")):
        result["skipped"] = "Ray failure or vignetting, wavefront summary withheld"
        return
    for row in fields:
        for code, rings in (("RWCE", 20), ("RWCH", 12)):
            operand = getattr(api.Editors.MFE.MeritOperandType, code)
            value = system.MFE.GetOperandValue(operand, rings, 1, row["Hx"],
                                                row["Hy"], 0., 0., 0., 0.)
            if not math.isfinite(value) or value < 0:
                raise RuntimeError("Invalid wavefront operand " + code)
            row[code + str(rings) + "_nm"] = value * wavelengths[0]
    result["max_nm"] = {key: max(v[key] for v in fields)
                        for key in ("RWCE20_nm", "RWCH12_nm")}


def run(result):
    parser = Parser(description=__doc__)
    parser.add_argument("--model", required=True, help="Trusted, self-contained .zmx or .zos")
    parser.add_argument("--install-dir", default=os.environ.get("ZOS_ROOT"),
                        help="OpticStudio installation directory (default: ZOS_ROOT)")
    args = parser.parse_args()
    if not args.install_dir:
        raise ValueError("Set ZOS_ROOT or pass --install-dir for the OpticStudio installation")
    source = local_path(args.model)
    if source.suffix.lower() not in (".zmx", ".zos") or not source.is_file():
        raise ValueError("Select an existing .zmx or .zos lens file")
    installation = local_path(args.install_dir)
    result.update(source=str(source), sha256=sha256(source))
    try:
        with tempfile.TemporaryDirectory(prefix="rayloom_") as tmp:
            lens = Path(tmp) / ("probe" + source.suffix)
            with source.open("rb") as src, lens.open("xb") as dst:
                for block in iter(lambda: src.read(1048576), b""):
                    dst.write(block)
            if sha256(lens) != result["sha256"]:
                raise RuntimeError("Source changed while copying")
            api = load_api(installation)
            connection = api.ZOSAPI_Connection()
            app = connection.CreateNewApplication()
            if app is None:
                raise RuntimeError("Cannot open an independent application")
            try:
                system = capability_check(api, app, result)
                if not system.LoadFile(str(lens), False) or not lens.samefile(system.SystemFile):
                    raise RuntimeError("Temporary lens failed to load")
                inspect(api, system, result)
            finally:
                app.CloseApplication()
    finally:
        result["source_unchanged"] = sha256(source) == result["sha256"]
    if not result["source_unchanged"]:
        raise RuntimeError("Input source changed during the check")


if __name__ == "__main__":
    report = {}
    try:
        run(report)
        state = "partial" if "skipped" in report else "measured"
        output = json.dumps(dict(report, status=state), allow_nan=False)
    except Exception as error:
        report.pop("max_nm", None)
        report.update(status="error", error=type(error).__name__ + ": " + str(error))
        try:
            output = json.dumps(report, allow_nan=False)
        except ValueError:
            output = json.dumps({"status": "error", "error": report["error"]})
        print(output)
        sys.exit(1)
    print(output)
    sys.exit(0 if state == "measured" else 2)
