"""sorolens (prototype): readable interface docs for any deployed Soroban contract.

Usage: python sorolens.py docs <CONTRACT_ID> [--rpc URL]
"""
import argparse
import os
import sys

from stellar_sdk import SorobanServer, xdr

TESTNET_RPC = "https://soroban-testnet.stellar.org"
NETWORKS = {  # name -> (default public RPC, network passphrase); override the RPC with --rpc
    "testnet": (TESTNET_RPC, "Test SDF Network ; September 2015"),
    "mainnet": ("https://mainnet.sorobanrpc.com", "Public Global Stellar Network ; September 2015"),
}


def _s(b):
    if hasattr(b, "sc_symbol"):
        b = b.sc_symbol
    return b.decode() if isinstance(b, (bytes, bytearray)) else str(b)


def tname(t):
    """Render an SCSpecTypeDef as a Rust-like type string."""
    k = xdr.SCSpecType(t.type)
    n = k.name.replace("SC_SPEC_TYPE_", "").lower()
    if k == xdr.SCSpecType.SC_SPEC_TYPE_OPTION:
        return f"Option<{tname(t.option.value_type)}>"
    if k == xdr.SCSpecType.SC_SPEC_TYPE_RESULT:
        return f"Result<{tname(t.result.ok_type)}, {tname(t.result.error_type)}>"
    if k == xdr.SCSpecType.SC_SPEC_TYPE_VEC:
        return f"Vec<{tname(t.vec.element_type)}>"
    if k == xdr.SCSpecType.SC_SPEC_TYPE_MAP:
        return f"Map<{tname(t.map.key_type)}, {tname(t.map.value_type)}>"
    if k == xdr.SCSpecType.SC_SPEC_TYPE_TUPLE:
        return "(" + ", ".join(tname(v) for v in t.tuple.value_types) + ")"
    if k == xdr.SCSpecType.SC_SPEC_TYPE_BYTES_N:
        return f"BytesN<{t.bytes_n.n.uint32 if hasattr(t.bytes_n.n, 'uint32') else t.bytes_n.n}>"
    if k == xdr.SCSpecType.SC_SPEC_TYPE_UDT:
        return _s(t.udt.name)
    return n


# Stellar Asset Contracts (SAC) are built into the host and have no Wasm spec: read-only token interface.
SAC_READ = {"decimals": [], "name": [], "symbol": [], "admin": [], "balance": ["id"],
            "allowance": ["from", "spender"], "authorized": ["id"]}


def _sac_call(cid, rpc, fn, raw_args, passphrase):
    from stellar_sdk import scval
    from stellar_sdk.contract import ContractClient

    if fn not in SAC_READ or len(raw_args) != len(SAC_READ[fn]):
        raise SystemExit("Stellar Asset Contract: read-only functions are "
                         + ", ".join(f"{k}({', '.join(v)})" for k, v in SAC_READ.items()))
    params = [scval.to_address(a) for a in raw_args]
    res = ContractClient(cid, rpc, passphrase).invoke(fn, params, simulate=True).result()
    return _jsonable(scval.to_native(res))


def docs(cid, rpc):
    from stellar_sdk.exceptions import SACHasNoWasmError

    s = SorobanServer(rpc)
    try:
        sp = s.get_contract_spec(cid)
    except SACHasNoWasmError:
        lines = [f"# Contract `{cid}` (Stellar Asset Contract)", "", "Built-in token (SEP-41). Read-only functions:"]
        lines += [f"- `{k}({', '.join(a + ': address' for a in v)})`" for k, v in SAC_READ.items()]
        lines += ["- write: transfer, transfer_from, approve, burn, burn_from, mint, clawback, set_admin, set_authorized"]
        return "\n".join(lines)
    out = [f"# Contract `{cid}`", ""]
    out.append(f"## Functions ({len(sp.functions)})")
    for f in sp.functions:
        args = ", ".join(f"{_s(i.name)}: {tname(i.type)}" for i in f.inputs)
        ret = ", ".join(tname(o) for o in f.outputs) or "()"
        out.append(f"- `{_s(f.name)}({args}) -> {ret}`")
        if f.doc:
            out.append(f"  {_s(f.doc)}")
    if sp.structs:
        out += ["", f"## Structs ({len(sp.structs)})"]
        for st in sp.structs:
            fields = ", ".join(f"{_s(x.name)}: {tname(x.type)}" for x in st.fields)
            out.append(f"- `{_s(st.name)} {{ {fields} }}`")
    if getattr(sp, "unions", None):
        out += ["", f"## Unions ({len(sp.unions)})"]
        for un in sp.unions:
            cases = []
            for c in un.cases:
                if c.kind == xdr.SCSpecUDTUnionCaseV0Kind.SC_SPEC_UDT_UNION_CASE_VOID_V0:
                    cases.append(_s(c.void_case.name))
                else:
                    tc = c.tuple_case
                    cases.append(f"{_s(tc.name)}(" + ", ".join(tname(t) for t in tc.type) + ")")
            out.append(f"- `enum {_s(un.name)} {{ {' | '.join(cases)} }}`")
    if getattr(sp, "enums", None):
        out += ["", f"## Enums ({len(sp.enums)})"]
        for en in sp.enums:
            cs = ", ".join(f"{_s(c.name)} = {c.value.uint32 if hasattr(c.value, 'uint32') else c.value}" for c in en.cases)
            out.append(f"- `enum {_s(en.name)} {{ {cs} }}`")
    if sp.error_enums:
        out += ["", "## Errors"]
        for en in sp.error_enums:
            for c in en.cases:
                out.append(f"- `{_s(en.name)}::{_s(c.name)} = {c.value.uint32 if hasattr(c.value, 'uint32') else c.value}`")
    if sp.events:
        out += ["", f"## Events ({len(sp.events)})"]
        for ev in sp.events:
            out.append(f"- `{_s(ev.name)}`")
    return "\n".join(out)


def _jsonable(v):
    from stellar_sdk import Address
    if isinstance(v, Address):
        return v.address
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    if isinstance(v, dict):
        return {str(_jsonable(k)): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, int) and abs(v) > 2**53:
        return str(v)
    return v


def _post(url, rec, tries=3):
    """POST one decoded event as JSON; retry with backoff, never crash the tail."""
    import json, time, urllib.request
    data = json.dumps(rec).encode()
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
            return True
        except Exception as ex:  # noqa: BLE001
            if i == tries - 1:
                print(f"webhook failed: {ex}", file=sys.stderr)
            time.sleep(2 ** i)
    return False


def events(cid, rpc, back, follow, interval=5.0, webhook=None, state=None):
    """Print contract events as JSON lines (topics/value decoded to native types)."""
    import json
    import time
    from stellar_sdk import scval
    from stellar_sdk.soroban_rpc import EventFilter, EventFilterType

    s = SorobanServer(rpc)
    try:
        evspecs = list(s.get_contract_spec(cid).events)
    except Exception:  # SACs (no wasm) or spec without events
        evspecs = []

    def name_fields(topics, value):
        """Use the contract's event spec to label topic/data params, if one matches."""
        for es in evspecs:
            pre = [_s(p) for p in es.prefix_topics]
            if [str(t) for t in topics[: len(pre)]] != pre:
                continue
            out, rest = {"event": _s(es.name)}, list(topics[len(pre):])
            data_params = []
            for p in es.params:
                if p.location == xdr.SCSpecEventParamLocationV0.SC_SPEC_EVENT_PARAM_LOCATION_TOPIC_LIST:
                    out[_s(p.name)] = rest.pop(0) if rest else None
                else:
                    data_params.append(_s(p.name))
            fmt = es.data_format
            if fmt == xdr.SCSpecEventDataFormat.SC_SPEC_EVENT_DATA_FORMAT_SINGLE_VALUE and data_params:
                out[data_params[0]] = value
            elif fmt == xdr.SCSpecEventDataFormat.SC_SPEC_EVENT_DATA_FORMAT_VEC and isinstance(value, list):
                out.update(dict(zip(data_params, value)))
            elif isinstance(value, dict):
                out.update(value)
            return out
        return None

    SAC_TOPICS = {"transfer": ["from", "to"], "mint": ["admin", "to"], "burn": ["from"],
                  "clawback": ["admin", "from"], "approve": ["from", "spender"],
                  "set_admin": ["admin"], "set_authorized": ["admin", "id"]}

    def sac_fields(topics, value):
        """Label SEP-41 / Stellar Asset Contract events (topic[0] = event name, last topic = asset)."""
        if not topics or topics[0] not in SAC_TOPICS:
            return None
        out = {"event": topics[0]}
        out.update(zip(SAC_TOPICS[topics[0]], topics[1:]))
        if len(topics) > 1 + len(SAC_TOPICS[topics[0]]):
            out["asset"] = topics[-1]
        if isinstance(value, dict):
            out.update(value)
        else:
            out["amount"] = value
        return out

    start = max(1, s.get_latest_ledger().sequence - back)
    flt = [EventFilter(event_type=EventFilterType.CONTRACT, contract_ids=[cid])]
    cursor = None
    if state and os.path.exists(state):
        cursor = open(state).read().strip() or None  # resume where the last run stopped
    while True:
        if cursor:
            r = s.get_events(filters=flt, cursor=cursor, limit=100)
        else:
            r = s.get_events(start_ledger=start, filters=flt, limit=100)
        for e in r.events:
            rec = {
                "ledger": e.ledger,
                "tx": e.transaction_hash,
                "topics": [_jsonable(scval.to_native(xdr.SCVal.from_xdr(t))) for t in e.topic],
                "value": _jsonable(scval.to_native(xdr.SCVal.from_xdr(e.value))),
            }
            named = name_fields(rec["topics"], rec["value"]) if evspecs else sac_fields(rec["topics"], rec["value"])
            if named:
                rec["named"] = named
            print(json.dumps(rec), flush=True)
            if webhook:
                _post(webhook, rec)
        cursor = r.cursor or cursor
        if state and cursor:
            with open(state + ".tmp", "w") as f:
                f.write(cursor)
            os.replace(state + ".tmp", state)
        if len(r.events) == 100:
            continue  # more history pending: page on without sleeping
        if not follow:
            return
        time.sleep(interval)


def call(cid, rpc, fn, raw_args, passphrase):
    """Read-only simulate a contract function; CLI args are converted using the spec types."""
    from stellar_sdk import scval
    from stellar_sdk.contract import ContractClient

    from stellar_sdk.exceptions import SACHasNoWasmError

    try:
        sp = SorobanServer(rpc).get_contract_spec(cid)
    except SACHasNoWasmError:
        return _sac_call(cid, rpc, fn, raw_args, passphrase)
    f = next((x for x in sp.functions if _s(x.name) == fn), None)
    if f is None:
        raise SystemExit(f"no function {fn}; see `sorolens docs {cid}`")
    T = xdr.SCSpecType
    conv = {
        T.SC_SPEC_TYPE_U32: lambda v: scval.to_uint32(int(v)),
        T.SC_SPEC_TYPE_I32: lambda v: scval.to_int32(int(v)),
        T.SC_SPEC_TYPE_U64: lambda v: scval.to_uint64(int(v)),
        T.SC_SPEC_TYPE_I64: lambda v: scval.to_int64(int(v)),
        T.SC_SPEC_TYPE_U128: lambda v: scval.to_uint128(int(v)),
        T.SC_SPEC_TYPE_I128: lambda v: scval.to_int128(int(v)),
        T.SC_SPEC_TYPE_BOOL: lambda v: scval.to_bool(v.lower() in ("1", "true", "yes")),
        T.SC_SPEC_TYPE_STRING: scval.to_string,
        T.SC_SPEC_TYPE_SYMBOL: scval.to_symbol,
        T.SC_SPEC_TYPE_ADDRESS: scval.to_address,
        T.SC_SPEC_TYPE_BYTES: lambda v: scval.to_bytes(bytes.fromhex(v)),
    }
    import json as _json

    udts = {}
    for kind, lst in (("struct", sp.structs), ("union", sp.unions), ("enum", sp.enums)):
        for u in lst:
            udts[_s(u.name)] = (kind, u)

    def cv(t, v):
        """Convert a JSON-decoded (or raw CLI string) value to an SCVal for spec type t."""
        k = T(t.type)
        if k in conv:
            if isinstance(v, bool):
                v = str(v).lower()
            return conv[k](v if isinstance(v, str) else str(v))
        if k == T.SC_SPEC_TYPE_VOID:
            return scval.to_void()
        if k == T.SC_SPEC_TYPE_BYTES_N:
            return scval.to_bytes(bytes.fromhex(v))
        if k == T.SC_SPEC_TYPE_OPTION:
            return scval.to_void() if v is None else cv(t.option.value_type, v)
        if k == T.SC_SPEC_TYPE_VEC:
            return scval.to_vec([cv(t.vec.element_type, x) for x in v])
        if k == T.SC_SPEC_TYPE_MAP:
            return scval.to_map({cv(t.map.key_type, kk): cv(t.map.value_type, vv) for kk, vv in v.items()})
        if k == T.SC_SPEC_TYPE_TUPLE:
            return scval.to_vec([cv(et, x) for et, x in zip(t.tuple.value_types, v)])
        if k == T.SC_SPEC_TYPE_UDT:
            name = _s(t.udt.name)
            if name not in udts:
                raise SystemExit(f"unknown type {name}")
            kind, u = udts[name]
            if kind == "struct":
                return scval.to_struct({_s(fl.name): cv(fl.type, v[_s(fl.name)]) for fl in u.fields})
            if kind == "enum":  # accept the case name or its number
                byname = {_s(c.name): c.value.uint32 if hasattr(c.value, "uint32") else c.value for c in u.cases}
                if v in byname:
                    return scval.to_uint32(int(byname[v]))
                if str(v).isdigit():
                    return scval.to_uint32(int(v))
                raise SystemExit(f"{name}: expected one of {sorted(byname)} or a number, got {v!r}")
            # union: "Case" or {"Case": [values...]}
            case, vals = (v, []) if isinstance(v, str) else next(iter(v.items()))
            for c in u.cases:
                tv = c.tuple_case
                cname = _s((tv or c.void_case).name)
                if cname == case:
                    items = [scval.to_symbol(cname)] + [cv(ty, x) for ty, x in zip(tv.type if tv else [], vals)]
                    return scval.to_vec(items)
            raise SystemExit(f"{name}: no case {case}")
        raise SystemExit(f"type {tname(t)} not supported yet")

    if len(raw_args) != len(f.inputs):
        raise SystemExit(f"{fn} takes {len(f.inputs)} args, got {len(raw_args)}")
    params = []
    for inp, v in zip(f.inputs, raw_args):
        if T(inp.type.type) not in conv:  # complex types are passed as JSON
            try:
                v = _json.loads(v)
            except ValueError:
                pass
        params.append(cv(inp.type, v))
    c = ContractClient(cid, rpc, passphrase)
    res = c.invoke(fn, params, simulate=True).result()
    return _jsonable(scval.to_native(res))


def _items(md):
    """Map 'Section/name' -> spec line, from docs() Markdown."""
    import re
    out, sec = {}, ""
    for ln in md.splitlines():
        if ln.startswith("## "):
            sec = ln[3:].split(" (")[0]
        elif ln.startswith("- `"):
            body = ln[3:].rstrip("`")
            m = re.match(r"(?:enum )?([A-Za-z0-9_:]+)", body)
            out[f"{sec}/{m.group(1) if m else body}"] = body
    return out


def diff(cid_a, cid_b, rpc):
    """Compare two deployed contract interfaces (e.g. before/after an upgrade)."""
    a, b = _items(docs(cid_a, rpc)), _items(docs(cid_b, rpc))
    lines = [f"# Interface diff", f"A: `{cid_a}`", f"B: `{cid_b}`", ""]
    for k in sorted(set(a) | set(b)):
        if k not in b:
            lines.append(f"- removed  {k}: `{a[k]}`")
        elif k not in a:
            lines.append(f"+ added    {k}: `{b[k]}`")
        elif a[k] != b[k]:
            lines.append(f"~ changed  {k}: `{a[k]}` -> `{b[k]}`")
    if len(lines) == 4:
        lines.append("No interface differences.")
    return "\n".join(lines)


def md_to_html(md, title="sorolens"):
    import html, re
    def inline(t):
        t = html.escape(t)
        t = re.sub(r"`([^`]*)`", r"<code>\1</code>", t)
        return re.sub(r"\[([^\]]+)\]\(([A-Za-z0-9_.\-/]+)\)", r'<a href="\2">\1</a>', t)
    body, in_ul = [], False
    for ln in md.split("\n"):
        if ln.startswith("- "):
            if not in_ul:
                body.append("<ul>"); in_ul = True
            body.append(f"<li>{inline(ln[2:])}")
            continue
        if ln.startswith("  ") and in_ul and ln.strip():
            body.append(f"<br><small>{inline(ln.strip())}</small>")
            continue
        if in_ul:
            body.append("</ul>"); in_ul = False
        if ln.startswith("## "):
            body.append(f"<h2>{inline(ln[3:])}</h2>")
        elif ln.startswith("# "):
            body.append(f"<h1>{inline(ln[2:])}</h1>")
        elif ln.strip():
            body.append(f"<p>{inline(ln)}</p>")
    if in_ul:
        body.append("</ul>")
    css = "body{font-family:system-ui,sans-serif;max-width:900px;margin:2em auto;padding:0 1em;line-height:1.5}code{background:#f3f3f3;padding:1px 4px;border-radius:3px}h1 code{font-size:.6em;word-break:break-all}li{margin:.3em 0}small{color:#555}"
    return f"<!doctype html><html><head><meta charset=utf-8><title>{html.escape(title)}</title><style>{css}</style></head><body>" + "\n".join(body) + "</body></html>"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sorolens")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("docs")
    d.add_argument("contract_id", nargs="+")
    d.add_argument("--out", default=None, help="write one page per contract + index into DIR")
    d.add_argument("--rpc", default=None)
    d.add_argument("--html", action="store_true", help="output a standalone HTML page")
    e = sub.add_parser("events")
    e.add_argument("contract_id")
    e.add_argument("--rpc", default=None)
    e.add_argument("--back", type=int, default=2000, help="ledgers to look back")
    e.add_argument("--follow", action="store_true")
    e.add_argument("--webhook", default=None, help="POST each decoded event as JSON to URL")
    e.add_argument("--state", default=None, help="cursor file: resume from it and update it after each page")
    c = sub.add_parser("call", help="read-only simulate (nothing is signed or submitted)")
    c.add_argument("contract_id")
    c.add_argument("function")
    c.add_argument("args", nargs="*")
    c.add_argument("--rpc", default=None)
    c.add_argument("--passphrase", default=None)
    df = sub.add_parser("diff", help="compare two deployed contract interfaces")
    df.add_argument("contract_a")
    df.add_argument("contract_b")
    df.add_argument("--rpc", default=None)
    for p in (d, e, c, df):
        p.add_argument("--network", choices=sorted(NETWORKS), default="testnet")
    a = ap.parse_args(argv)
    rpc0, pp0 = NETWORKS[a.network]
    a.rpc = a.rpc or rpc0
    if a.cmd == "call":
        a.passphrase = a.passphrase or pp0
    if a.cmd == "call":
        import json
        print(json.dumps(call(a.contract_id, a.rpc, a.function, a.args, a.passphrase)))
        return 0
    if a.cmd == "docs":
        if not a.out:
            for cid in a.contract_id:
                md = docs(cid, a.rpc)
                print(md_to_html(md, cid) if a.html else md)
            return 0
        import os
        os.makedirs(a.out, exist_ok=True)
        ext = "html" if a.html else "md"
        index = ["# Contracts", ""]
        for cid in a.contract_id:
            md = docs(cid, a.rpc)
            with open(os.path.join(a.out, f"{cid}.{ext}"), "w") as fh:
                fh.write(md_to_html(md, cid) if a.html else md + "\n")
            n = next((l for l in md.splitlines() if l.startswith("## Functions")), "")
            index.append(f"- [{cid}]({cid}.{ext}) {n[3:]}")
        idx = "\n".join(index)
        with open(os.path.join(a.out, f"index.{ext}"), "w") as fh:
            fh.write(md_to_html(idx, "sorolens index") if a.html else idx + "\n")
        print(f"wrote {len(a.contract_id)} pages + index.{ext} to {a.out}")
    elif a.cmd == "diff":
        print(diff(a.contract_a, a.contract_b, a.rpc))
    elif a.cmd == "events":
        events(a.contract_id, a.rpc, a.back, a.follow, webhook=a.webhook, state=a.state)


if __name__ == "__main__":
    sys.exit(main())
