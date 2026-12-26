"""Rayloom. python -I -B -S rayloom.py [--project DIR] list | call TOOL | mcp TOOL | serve"""
import argparse
import json
import math
from pathlib import Path
from functools import partial
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from checks import (darkfield_clearance, integrity, need, paired_trials, parse, sensitivity,
                    preflight, wilson)
from review import review_duv
from surface import audit_surface
from trace import trace_bundle

VERSION = "1.0.0"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = 2048 * 1024


def obj(properties, optional=()):
    return dict(type="object", properties=properties, additionalProperties=False,
                required=[k for k in properties if k not in optional])


def array(items, low, high):
    return dict(type="array", items=items, minItems=low, maxItems=high)


def integer(lo, hi):
    return dict(type="integer", minimum=lo, maximum=hi)


def validate(v, s, key="arguments"):
    t = s["type"]
    if t == "object":
        need(isinstance(v, dict), key+" must be an object")
        need(set(v) <= set(s["properties"]), key+" contains unexpected keys")
        for k in s["required"]:
            need(k in v, key+" missing "+k)
        for k, x in v.items():
            validate(x, s["properties"][k], key+"."+k)
    elif t == "array":
        need(isinstance(v, list) and s["minItems"] <= len(v) <= s["maxItems"], key+" has wrong array size")
        for i, x in enumerate(v):
            validate(x, s["items"], "%s[%d]" % (key, i))
    elif t == "string":
        need(isinstance(v, str) and 0 < len(v) <= s["maxLength"], key+" invalid string")
    else:
        if isinstance(t, list) and "null" in t and v is None:
            return
        need(type(v) in (float, int) and math.isfinite(v) and
             (t != "integer" or type(v) is int), key+" invalid number")
        need(s.get("minimum", -math.inf) <= v <= s.get("maximum", math.inf)
             and s.get("exclusiveMinimum", -math.inf) < v < s.get("exclusiveMaximum", math.inf),
             key+" out of bounds")


def native(path):
    # The executable and the single trusted lens are fixed by the local launcher.
    p = subprocess.run([sys.executable, "-E", "-B", str(HERE/"zos_probe.py"),
                        "--model", str(path)], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, cwd=str(HERE), stdin=subprocess.DEVNULL)
    records = [parse(line) for line in p.stdout.splitlines() if line.startswith(b"{")]
    need(len(records) == 1, "No unique ZOS-API result. Run zos_probe.py directly for diagnostics.")
    result = records[0]
    result["native_exit_code"] = p.returncode
    result["other_output_lines"] = len(p.stdout.splitlines())-1 + len(p.stderr.splitlines())
    need(p.returncode in (0, 2) and result.get("source_unchanged"), result.get("error","Native probe failed"))
    return result


def tools(root, model):
    pos = dict(type="number", exclusiveMinimum=0)
    zero = dict(type="number", minimum=0)
    num = dict(type="number")
    text = dict(type="string", maxLength=160)
    count = integer(1, 100000000)
    angle = dict(type="number", minimum=0, exclusiveMaximum=90)
    shape = dict(radius_mm=dict(type=["number","null"], description="Signed mm, null for plane base"),
                 semi_mm=pos, conic=num, even_mm=array(num, 0, 16))
    ray_face = obj(dict(shape, thickness_mm=zero, n_after=pos), ["conic","even_mm"])
    case = obj(dict(label=text, csv=text, column=text))
    out = {}
    def add(name, desc, fn, props, optional=()):
        out[name] = (dict(name=name, description=desc, inputSchema=obj(props, optional),
            annotations=dict(readOnlyHint=name != "zos_recheck", destructiveHint=False,
                             idempotentHint=True, openWorldHint=False)), fn)
    add("preflight", "Ideal infinite-conjugate object-side estimates. Lengths mm, vacuum wavelength nm. n_object defaults to 1.",
        preflight, dict(wavelength_nm=pos, object_na=pos, field_diameter_mm=pos, wd_mm=pos, efl_mm=pos,
                        tube_mm=pos, n_object=pos), ["n_object"])
    add("trace_bundle", "Geometric trace from entrance stop to one plane. Signed radii or null, A4 upwards, mm. Fields in degrees. Defaults 6 rings x 24 azimuths, n_in 1.",
        trace_bundle, dict(surfaces=array(ray_face,1,64), pupil_radius_mm=pos, stop_gap_mm=zero,
                           field_angles_deg=array(num,1,41), n_in=pos, rings=integer(1,64),
                           azimuths=integer(4,360)), ["n_in","rings","azimuths"])
    add("audit_surface", "Even asphere or sphere, mm, A4 A6 ... in mm^(1-p). Sag, slopes, fitted sphere departure. Use odd samples.",
        audit_surface, dict(shape, samples=integer(33,2049)), ["conic","even_mm","samples"])
    add("darkfield_clearance", "External illumination clearance at profile points (z from sample, r from axis). Angles from sample normal. Divergence is half-angle. All lengths mm.",
        darkfield_clearance, dict(profile=array(obj(dict(z_mm=pos, r_mm=zero)),1,20000),
                                  angle_deg=angle, divergence_deg=angle, travel_mm=zero, scan_radius_mm=zero,
                                  beam_radius_mm=zero, reserve_mm=zero, max_collection_deg=angle), ["max_collection_deg"])
    add("wilson", "Wilson 95% interval for independent binomial trials under assumed tolerances.",
        wilson, dict(passed=integer(0,100000000), trials=count))
    if root:
        add("sensitivity", "Rank both signs of one-factor RMS wavefront trials before and after compensation. See CSV schema in references/run.md.",
            partial(sensitivity, root), dict(branch=text, table=text, expected_terms=integer(1,10000),
                                            rms_limit_nm=pos, top=integer(1,30)), ["top"])
        add("integrity", "Verify files listed in the pinned project's monitor.lock.json. No writes.",
            partial(integrity, root), {})
        add("paired_trials", "Match CSV pass flags by ID within the pinned project. Use branch '.' for root. Optional joint_column requires one file.",
            partial(paired_trials, root), dict(branch=text, scenarios=array(case,1,16), expected_trials=count,
                                              id_column=text, joint_column=text), ["id_column","joint_column"])
        add("review_duv", "Legacy 266 nm reverse air/silica exports only. Compare 9-field archive, pupil grid, aspheres and independent trace. Input object-side limits explicitly.",
            partial(review_duv, root), dict(branch=text, na_min=pos, field_diameter_mm=pos,
                                           wd_min_mm=zero, rms_limit_nm=pos))
    if model:
        add("zos_recheck", "Start standalone OpticStudio on a temporary copy of the single trusted lens selected at launch. Uses a license. No changes to the original.",
            partial(native, model), {})
    return out


def encode(data):
    return json.dumps(data, allow_nan=False, ensure_ascii=True, separators=(",",":")).encode("ascii")


def invoke(registry, name, args):
    spec, fn = registry[name]
    validate(args, spec["inputSchema"])
    value = fn(**args)
    encode(value)
    return value


def reply(i, result):
    return dict(jsonrpc="2.0", id=i, result=result)


def fault(i, code, message):
    return dict(jsonrpc="2.0", id=i, error=dict(code=code,message=message))


class Server:
    def __init__(self, registry):
        self.registry = registry
        self.phase = "new"

    def handle(self, req):
        if not (isinstance(req, dict) and req.get("jsonrpc") == "2.0" and isinstance(req.get("method"), str)):
            return fault(None,-32600,"Invalid request")
        cmd = req["method"]
        if "id" not in req:
            if cmd == "notifications/initialized" and self.phase == "agreed":
                self.phase = "ready"
            return None
        i = req["id"]
        if type(i) not in (int, str):
            return fault(None,-32600,"Bad request ID")
        p = req.get("params", {})
        if not isinstance(p, dict):
            return fault(i,-32602,"Object params required")
        if cmd == "ping":
            return reply(i,{})
        if cmd == "initialize":
            if self.phase != "new" or not (isinstance(p.get("protocolVersion"), str)
               and isinstance(p.get("capabilities"),dict) and isinstance(p.get("clientInfo"),dict)):
                return fault(i,-32602,"Invalid initialization")
            ver = p["protocolVersion"]
            self.phase = "agreed"
            return reply(i,dict(protocolVersion=ver if ver in PROTOCOLS else PROTOCOLS[0],
                                capabilities={"tools":{"listChanged":False}},
                                serverInfo=dict(name="rayloom",version=VERSION)))
        if self.phase != "ready":
            return fault(i,-32002,"Initialize first")
        if cmd == "tools/list":
            return reply(i,{"tools":[v[0] for v in self.registry.values()]})
        if cmd != "tools/call":
            return fault(i,-32601,"Unknown method")
        name = p.get("name")
        if not isinstance(name,str) or name not in self.registry:
            return fault(i,-32602,"Unknown or disabled tool")
        try:
            out = invoke(self.registry, name, p.get("arguments",{}))
            value, bad = encode(out).decode("ascii"), False
        except Exception as exc:
            value, bad = (type(exc).__name__ + ": " + str(exc))[:500], True
        return reply(i,dict(content=[dict(type="text",text=value)], isError=bad))

    def serve(self):
        while True:
            line = sys.stdin.buffer.readline(LIMIT+1)
            if not line:
                return
            if len(line) > LIMIT:
                while line and not line.endswith(b"\n"):
                    line = sys.stdin.buffer.readline(LIMIT+1)
                answer = fault(None,-32600,"Line too large")
            else:
                try:
                    answer = self.handle(parse(line))
                except (ValueError, RecursionError):
                    answer = fault(None,-32700,"Invalid JSON")
            if answer is not None:
                sys.stdout.buffer.write(encode(answer)+b"\n")
                sys.stdout.buffer.flush()


def local(path, is_file=False):
    if not path:
        return None
    p = Path(path)
    need(not str(p).startswith(("\\\\","//")), "Local path required")
    p = p.resolve(strict=True)
    need(not p.drive.startswith("\\\\") and (p.is_file() if is_file else p.is_dir() and p != p.parent),
         "Use a local project directory or lens file")
    if is_file:
        need(p.suffix.lower() in (".zos",".zmx"), "Select .zos or .zmx")
    return p


def via_mcp(name, arguments, project=None, model=None):
    """One-shot stdio client. Never edits the host's MCP configuration."""
    command = [sys.executable,"-I","-B","-S",str(HERE/"rayloom.py")]
    if project:
        command.extend(["--project",str(project)])
    if model:
        command.extend(["--native-model",str(model)])
    command.append("serve")
    def request(n, method, params):
        msg = dict(jsonrpc="2.0",method=method,params=params)
        if n is not None:
            msg["id"] = n
        line = encode(msg)+b"\n"
        need(len(line) <= LIMIT, "MCP line too large")
        return line
    init = dict(protocolVersion=PROTOCOLS[0],capabilities={},clientInfo=dict(name="rayloom-on-demand",version=VERSION))
    msg = request(1,"initialize",init)
    msg += request(None,"notifications/initialized",{})
    msg += request(2,"tools/list",{})
    msg += request(3,"tools/call",dict(name=name,arguments=arguments))
    p = subprocess.run(command, input=msg, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(HERE))
    replies = [parse(x) for x in p.stdout.splitlines()]
    need(p.returncode == 0 and [r.get("id") for r in replies] == [1,2,3], "Unexpected MCP stream")
    for r in replies:
        need("result" in r, str(r.get("error")))
    need(replies[0]["result"]["protocolVersion"] == PROTOCOLS[0], "MCP negotiation failed")
    need(name in {s["name"] for s in replies[1]["result"]["tools"]}, "Tool not advertised")
    result = replies[2]["result"]
    payload = result["content"][0]["text"]
    need(not result["isError"], payload)
    return parse(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", help="Local evidence directory. Enables archive tools.")
    parser.add_argument("--native-model", help="Pin one trusted local self-contained lens. Enables zos_recheck.")
    cmds = parser.add_subparsers(dest="mode", required=True)
    cmds.add_parser("serve")
    cmds.add_parser("list")
    for mode in ("call", "mcp"):
        call = cmds.add_parser(mode)
        call.add_argument("tool")
        call.add_argument("--input", help="JSON arguments file, otherwise stdin or {} if console")
    args = parser.parse_args()
    root, model = local(args.project), local(args.native_model, True)
    registry = tools(root, model)
    if args.mode == "serve":
        return Server(registry).serve()
    if args.mode == "list":
        data = [v[0] for v in registry.values()]
    else:
        if args.input:
            raw = Path(args.input).read_bytes()
        else:
            raw = b"" if sys.stdin.isatty() else sys.stdin.buffer.read(LIMIT+1)
        need(len(raw) <= LIMIT and args.tool in registry, "Unknown/disabled tool or JSON too large")
        payload = parse(raw) if raw.strip() else {}
        if args.mode == "mcp":
            data = via_mcp(args.tool, payload, root, model)
        else:
            data = invoke(registry, args.tool, payload)
    print(json.dumps(data, ensure_ascii=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        print(json.dumps({"error":type(err).__name__+": "+str(err)}), file=sys.stderr)
        sys.exit(1)
