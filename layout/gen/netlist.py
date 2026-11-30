"""Flatten the CHAOTIC_RNG_ANALOG SPICE macro into primitive devices.

Runs in plain Python (host or KLayout). Each flat device is a dict:
  name   hierarchical instance path, e.g. "XBIAS/XBRP/XBUF/XMPL"
  kind   "nmos" | "pmos" | "res" | "mim" | "pnp"
  nets   terminal -> flat net name   (MOS: d g s b; res: a b sub; mim: top bot; pnp: c b e)
  w, l   metres (MOS: per-device W; res: r_width/r_length; mim: c_width/c_length)
  m      multiplicity (MOS MULT)
  block  top-level instance it belongs to ("XBIAS", "XDAC", ...)
Nets are named by the top-level net where they connect to one, otherwise by
"<instance path>/<local net>".
"""
from __future__ import annotations
import re
from pathlib import Path

SI = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9}


def _number(text: str, params: dict) -> float:
    text = text.strip().strip("{}")
    if not re.fullmatch(r"[0-9A-Za-z_.+\-*/() eE]+", text):
        raise ValueError(f"bad expression {text!r}")

    def repl(match):
        token = match.group(0)
        number = re.fullmatch(r"([0-9.]+(?:[eE][+-]?[0-9]+)?)(meg|[fpnumkg])?", token, re.I)
        if number:
            return repr(float(number.group(1)) * SI.get((number.group(2) or "").lower(), 1.0))
        if token in params:
            return repr(params[token])
        raise ValueError(f"unknown symbol {token!r} in {text!r}")
    expr = re.sub(r"[0-9.]+(?:[eE][+-]?[0-9]+)?(?:meg|[fpnumkg])?(?![A-Za-z_])|[A-Za-z_][A-Za-z_0-9]*", repl, text, flags=re.I)
    return float(eval(expr, {"__builtins__": {}}))  # noqa: S307 - restricted arithmetic only


def logical_lines(text: str):
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("*"):
            continue
        if line.startswith("+"):
            out[-1] += " " + line[1:].strip()
        else:
            out.append(line)
    return out


def parse(path: Path):
    params, subckts, current = {}, {}, None
    for line in logical_lines(Path(path).read_text()):
        tokens = line.split()
        key = tokens[0].lower()
        if key == ".param":
            for assignment in " ".join(tokens[1:]).split():
                name, value = assignment.split("=", 1)
                params[name] = _number(value, params)
        elif key == ".subckt":
            pins, defaults = [], {}
            for t in tokens[2:]:
                if t.lower() == "params:":
                    continue
                if "=" in t:
                    k, v = t.split("=", 1)
                    defaults[k] = v
                else:
                    pins.append(t)
            current = subckts[tokens[1]] = dict(pins=pins, defaults=defaults, lines=[])
        elif key == ".ends":
            current = None
        elif current is not None:
            current["lines"].append(tokens)
    return params, subckts


def flatten(path: Path, top: str = "CHAOTIC_RNG_ANALOG"):
    params, subckts = parse(path)
    devices = []

    def visit(name, prefix, netmap, local):
        sub = subckts[name]
        scope = dict(params)
        for k, v in sub["defaults"].items():
            scope[k] = _number(v, dict(scope, **local)) if k not in local else local[k]
        scope.update(local)

        def net(n):
            if n in netmap:
                return netmap[n]
            return f"{prefix}{n}" if prefix else n
        for tokens in sub["lines"]:
            inst = tokens[0]
            args = [t for t in tokens[1:] if "=" not in t]
            kv = dict(t.split("=", 1) for t in tokens[1:] if "=" in t)
            model = args[-1]
            path_ = f"{prefix}{inst}"
            if model in ("GF180_NMOS", "GF180_PMOS"):
                d, g, s, b = (net(x) for x in args[:4])
                devices.append(dict(name=path_, kind="nmos" if model == "GF180_NMOS" else "pmos",
                                    nets=dict(d=d, g=g, s=s, b=b), w=_number(kv["W"], scope),
                                    l=_number(kv["L"], scope), m=int(round(_number(kv["MULT"], scope)))))
            elif model == "ppolyf_u_1k":
                a, b, sub_ = (net(x) for x in args[:3])
                devices.append(dict(name=path_, kind="res", nets=dict(a=a, b=b, sub=sub_),
                                    w=_number(kv["r_width"], scope), l=_number(kv["r_length"], scope), m=1))
            elif model == "pnp_10p00x10p00":
                c, b, e = (net(x) for x in args[:3])
                devices.append(dict(name=path_, kind="pnp", nets=dict(c=c, b=b, e=e), w=10e-6, l=10e-6, m=1))
            elif model == "cap_mim_2f0_m4m5_noshield":
                top_, bot = (net(x) for x in args[:2])
                devices.append(dict(name=path_, kind="mim", nets=dict(top=top_, bot=bot),
                                    w=_number(kv["c_width"], scope), l=_number(kv["c_length"], scope), m=1))
            elif model in subckts:
                child = subckts[model]
                local = {k: _number(v, scope) for k, v in kv.items()}
                visit(model, f"{path_}/", {p: net(a) for p, a in zip(child["pins"], args[:-1])}, local)
            else:
                raise ValueError(f"unknown model {model} in {name}")
    visit(top, "", {p: p for p in subckts[top]["pins"]}, {})
    for d in devices:
        d["block"] = d["name"].split("/")[0]
    return subckts[top]["pins"], devices


if __name__ == "__main__":
    import collections
    import sys
    pins, devs = flatten(Path(sys.argv[1]))
    print(len(pins), "pins,", len(devs), "devices")
    by = collections.Counter((d["block"], d["kind"]) for d in devs)
    for k, v in sorted(by.items()):
        print(k, v)
    nets = collections.Counter(n for d in devs for n in d["nets"].values())
    print(len(nets), "nets")
