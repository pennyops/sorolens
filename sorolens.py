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


def _doc_lines(doc, pad="  "):
    """Doc comment -> list-item continuation lines (every line indented, blanks dropped)."""
    return [f"{pad}{l.strip()}" for l in _s(doc).splitlines() if l.strip()] if doc else []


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
        out += _doc_lines(f.doc)
    if sp.structs:
        out += ["", f"## Structs ({len(sp.structs)})"]
        for st in sp.structs:
            fields = ", ".join(f"{_s(x.name)}: {tname(x.type)}" for x in st.fields)
            out.append(f"- `{_s(st.name)} {{ {fields} }}`")
            out += _doc_lines(st.doc)
            out += [f"  `{_s(x.name)}`: {l}" for x in st.fields for l in _doc_lines(x.doc, "")[:1]]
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
            out += _doc_lines(un.doc)
    if getattr(sp, "enums", None):
        out += ["", f"## Enums ({len(sp.enums)})"]
        for en in sp.enums:
            cs = ", ".join(f"{_s(c.name)} = {c.value.uint32 if hasattr(c.value, 'uint32') else c.value}" for c in en.cases)
            out.append(f"- `enum {_s(en.name)} {{ {cs} }}`")
            out += _doc_lines(en.doc)
    if sp.error_enums:
        out += ["", "## Errors"]
        for en in sp.error_enums:
            for c in en.cases:
                out.append(f"- `{_s(en.name)}::{_s(c.name)} = {c.value.uint32 if hasattr(c.value, 'uint32') else c.value}`")
                out += _doc_lines(c.doc)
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


def _cursor_ledger(cursor):
    """Ledger number encoded in a Soroban RPC events cursor (TOID: ledger << 32 | tx/op order), or None."""
    try:
        return int(str(cursor).split("-")[0]) >> 32
    except (TypeError, ValueError):
        return None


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
        # Public RPCs scan a bounded ledger range per request, so a short (even empty) page does not
        # mean history is exhausted: keep paging until the cursor has caught up with the latest ledger.
        cl, latest = _cursor_ledger(r.cursor), getattr(r, "latest_ledger", None)
        if cl is not None and latest and cl < latest - 1:
            continue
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
            # union: "Case", {"Case": value}, {"Case": [values...]} or ["Case", values...]
            # (the list form is what `call`/`events` print, so output can be pasted back as input)
            if isinstance(v, str):
                case, vals = v, []
            elif isinstance(v, dict) and len(v) == 1:
                case, vals = next(iter(v.items()))
            elif isinstance(v, list) and v and isinstance(v[0], str):
                case, vals = v[0], v[1:]
            else:
                raise SystemExit(f'{name}: expected "Case", {{"Case": [values]}} or ["Case", values...], got {v!r}')
            for c in u.cases:
                tv = c.tuple_case
                cname = _s((tv or c.void_case).name)
                if cname == case:
                    types = list(tv.type) if tv else []
                    if not isinstance(vals, list):
                        vals = [vals]  # single payload given without a list: {"Other": "BTC"}
                    elif len(types) == 1 and len(vals) != 1 and (tname(types[0]).startswith(("Vec<", "Map<", "("))):
                        vals = [vals]  # the one payload is itself a list: {"Case": [1, 2, 3]}
                    if len(vals) != len(types):
                        raise SystemExit(f"{name}::{case} takes {len(types)} value(s), got {len(vals)}")
                    items = [scval.to_symbol(cname)] + [cv(ty, x) for ty, x in zip(types, vals)]
                    return scval.to_vec(items)
            raise SystemExit(f"{name}: no case {case!r}; cases: {[_s((c.tuple_case or c.void_case).name) for c in u.cases]}")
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


def oracle(cid, rpc, passphrase, assets, max_age=600, now=None, min_ttl_days=None):
    """Read a SEP-40 price feed: decimals + lastprice per asset, with age and a STALE flag (read-only).

    Reflector feeds also expose expires(asset) (unix seconds): when the feed stops being retained.
    That is reported as ttl_days; with min_ttl_days set, a feed closer to expiry is flagged EXPIRING."""
    import time
    now = int(now if now is not None else time.time())
    dec = int(call(cid, rpc, "decimals", [], passphrase))
    rows = []
    has_expires = True
    for asset in assets:
        arg = asset if asset.startswith("{") else '{"Other":"%s"}' % asset
        exp = None
        if has_expires:
            try:
                e = call(cid, rpc, "expires", [arg], passphrase)
                exp = int(e) if e is not None else None
            except Exception:  # not every SEP-40 feed has expires(); stop asking after the first miss
                has_expires = False
        ttl = None if exp is None else round((exp - now) / 86400, 1)
        expiring = bool(min_ttl_days is not None and ttl is not None and ttl < min_ttl_days)
        r = call(cid, rpc, "lastprice", [arg], passphrase)
        if not r:
            rows.append({"asset": asset, "price": None, "timestamp": None, "age_s": None, "stale": True,
                         "expires": exp, "ttl_days": ttl, "expiring": expiring})
            continue
        ts = int(r["timestamp"])
        rows.append({"asset": asset, "price": int(r["price"]) / 10 ** dec, "timestamp": ts,
                     "age_s": now - ts, "stale": now - ts > max_age,
                     "expires": exp, "ttl_days": ttl, "expiring": expiring})
    return {"contract": cid, "decimals": dec, "max_age": max_age, "min_ttl_days": min_ttl_days, "prices": rows}


TW_EVENTS = ("tw_init tw_fund tw_update tw_ms_change tw_ms_approve tw_release tw_dispute tw_ms_dispute "
             "tw_disp_resolve tw_disp_resolv tw_withdraw tw_ttl_extend").split()


def _rpc(rpc, method, params):
    import json
    import urllib.request
    req = urllib.request.Request(rpc, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "sorolens"})
    with urllib.request.urlopen(req, timeout=60) as f:
        r = json.load(f)
    if "error" in r:
        raise RuntimeError(f"{method}: {r['error']}")
    return r["result"]


def discover(rpc, back=115000, limit=20, max_pages=60, q=None):
    """Find Trustless Work escrows active in the last `back` ledgers (read-only, paged getEvents).
    Returns [{"contract", "events", "last_ledger", "kinds"}] sorted by most recent activity."""
    from stellar_sdk import scval
    q = q or (lambda m, p: _rpc(rpc, m, p))
    sym = lambda k: scval.to_symbol(k).to_xdr()
    # RPC allows at most 5 topic filters per filter object, so split the event names across filters
    filters = [{"type": "contract", "topics": [[sym(k), "**"] for k in TW_EVENTS[i:i + 5]]} for i in range(0, len(TW_EVENTS), 5)]
    latest = q("getLatestLedger", {})["sequence"]
    seen, cur = {}, None
    for _ in range(max_pages):
        p = {"filters": filters, "pagination": {"limit": 200}}
        if cur:
            p["pagination"]["cursor"] = cur
        else:
            p["startLedger"] = max(1, latest - back)
        r = q("getEvents", p)
        for e in r.get("events", []):
            d = seen.setdefault(e["contractId"], {"contract": e["contractId"], "events": 0, "last_ledger": 0, "kinds": {}})
            d["events"] += 1
            d["last_ledger"] = max(d["last_ledger"], int(e["ledger"]))
            k = _s(scval.to_native(xdr.SCVal.from_xdr(e["topic"][0]))) if e.get("topic") else "?"
            d["kinds"][k] = d["kinds"].get(k, 0) + 1
        nxt = r.get("cursor")
        # an empty page can still carry a cursor (the RPC scans a bounded ledger range per call), so keep paging
        if not nxt or nxt == cur:
            break
        cur = nxt
    return sorted(seen.values(), key=lambda d: (-d["last_ledger"], -d["events"]))[:limit]


def _ms_state(f):
    if f.get("disputed"):
        return "resolved" if f.get("resolved") else "DISPUTED"
    if f.get("released"):
        return "released"
    return "approved" if f.get("approved") else "open"


def escrow(cid, rpc, passphrase):
    """Trustless Work escrow status board from get_escrow (read-only)."""
    e = call(cid, rpc, "get_escrow", [], passphrase)
    tok = (e.get("trustline") or {}).get("address")
    dec = 7
    sym = ""
    if tok:
        try:
            dec = int(call(tok, rpc, "decimals", [], passphrase))
            sym = str(call(tok, rpc, "symbol", [], passphrase))
        except Exception:
            pass
    ms = []
    for i, m in enumerate(e.get("milestones", [])):
        amt = m.get("amount")
        f = dict(m.get("flags") or m)
        if not m.get("flags") and isinstance(e.get("flags"), dict):  # single-release: dispute/release flags live on the escrow
            f.update({k: v for k, v in e["flags"].items() if v})
        ms.append({"n": i, "amount": None if amt is None else int(amt) / 10 ** dec, "state": _ms_state(f),
                   "receiver": m.get("receiver") or (e.get("roles") or {}).get("receiver"), "description": m.get("description", "")})
    tot = {}
    for m in ms:
        if m["amount"] is not None:
            tot[m["state"]] = tot.get(m["state"], 0) + m["amount"]
    if e.get("amount") is not None:  # single-release escrow: one amount for the whole escrow
        tot["escrow_amount"] = int(e["amount"]) / 10 ** dec
    return {"contract": cid, "title": e.get("title"), "engagement_id": e.get("engagement_id"),
            "token": tok, "symbol": sym, "decimals": dec, "milestones": ms, "totals": tot}


def escrow_changes(old, new):
    """Diff two escrow() boards -> list of change events (used by escrow watch). old=None -> baseline."""
    cid = new["contract"]
    if old is None:
        return [{"type": "escrow.baseline", "escrow": cid, "milestone": None, "from": None, "to": None}]
    ev = []
    om = {m["n"]: m for m in old["milestones"]}
    nm = {m["n"]: m for m in new["milestones"]}
    for n in sorted(set(om) | set(nm)):
        a, b = om.get(n), nm.get(n)
        if a is None:
            ev.append({"type": "milestone.added", "escrow": cid, "milestone": n, "from": None, "to": b["state"]})
        elif b is None:
            ev.append({"type": "milestone.removed", "escrow": cid, "milestone": n, "from": a["state"], "to": None})
        elif a["state"] != b["state"]:
            kind = {"approved": "approved", "released": "released", "DISPUTED": "disputed",
                    "resolved": "dispute_resolved"}.get(b["state"], "status_changed")
            ev.append({"type": "milestone." + kind, "escrow": cid, "milestone": n, "from": a["state"], "to": b["state"]})
    done = lambda bd: bool(bd["milestones"]) and all(m["state"] in ("released", "resolved") for m in bd["milestones"])
    if done(new) and not done(old):
        ev.append({"type": "escrow.completed", "escrow": cid, "milestone": None, "from": None, "to": None})
    return ev


def watch(cids, rpc, passphrase, state=None, once=False, interval=30.0, webhook=None, exit_on=None, emit=print):
    """Poll escrow boards, emit change events as JSON lines (and to a webhook). Returns 10 when an event
    matching exit_on ('any' or a type suffix like 'disputed') was seen, else 0."""
    import json, time
    st = {}
    if state and os.path.exists(state):
        st = json.load(open(state)).get("escrows", {})
    hit = False
    while True:
        for cid in cids:
            new = escrow(cid, rpc, passphrase)
            for ev in escrow_changes(st.get(cid), new):
                emit(json.dumps(ev))
                if webhook:
                    _post(webhook, ev)
                if exit_on and ev["type"] != "escrow.baseline" and (exit_on == "any" or ev["type"].endswith(exit_on)):
                    hit = True
            st[cid] = new
        if state:
            tmp = state + ".tmp"
            json.dump({"version": 1, "escrows": st}, open(tmp, "w"))
            os.replace(tmp, state)
        if once or hit:
            return 10 if hit else 0
        time.sleep(interval)


def _items(md):
    """Map 'Section/name' -> spec line, from docs() Markdown."""
    import re
    out, sec = {}, "Functions"  # SAC docs list functions without a section header
    for ln in md.splitlines():
        if ln.startswith("## "):
            sec = ln[3:].split(" (")[0]
        elif ln.startswith("- `"):
            body = ln[3:].rstrip("`")
            m = re.match(r"(?:enum )?([A-Za-z0-9_:]+)", body)
            out[f"{sec}/{m.group(1) if m else body}"] = body
    return out


def diff_items(cid_a, cid_b, rpc, rpc_b=None):
    """Structured interface diff: list of {change, item, a, b} dicts (empty if identical)."""
    a, b = _items(docs(cid_a, rpc)), _items(docs(cid_b, rpc_b or rpc))
    out = []
    for k in sorted(set(a) | set(b)):
        if k not in b:
            out.append({"change": "removed", "item": k, "a": a[k], "b": None})
        elif k not in a:
            out.append({"change": "added", "item": k, "a": None, "b": b[k]})
        elif a[k] != b[k]:
            out.append({"change": "changed", "item": k, "a": a[k], "b": b[k]})
    return out


def diff(cid_a, cid_b, rpc, rpc_b=None):
    """Compare two deployed contract interfaces (e.g. before/after an upgrade), as text.

    rpc_b lets B live on another network (e.g. testnet build vs mainnet deploy)."""
    lines = [f"# Interface diff", f"A: `{cid_a}`", f"B: `{cid_b}`", ""]
    for c in diff_items(cid_a, cid_b, rpc, rpc_b):
        k = c["item"]
        if c["change"] == "removed":
            lines.append(f"- removed  {k}: `{c['a']}`")
        elif c["change"] == "added":
            lines.append(f"+ added    {k}: `{c['b']}`")
        else:
            lines.append(f"~ changed  {k}: `{c['a']}` -> `{c['b']}`")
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


def _main(argv=None):
    ap = argparse.ArgumentParser(prog="sorolens")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("docs")
    d.add_argument("contract_id", nargs="+")
    d.add_argument("--out", default=None, help="write one page per contract + index into DIR")
    d.add_argument("--rpc", default=None)
    d.add_argument("--html", action="store_true", help="output a standalone HTML page")
    d.add_argument("--json", action="store_true", help="print {contract_id: {Section/name: signature}} as JSON")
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
    df.add_argument("--network-b", choices=sorted(NETWORKS), default=None,
                    help="network of CONTRACT_B if different (e.g. testnet A vs mainnet B)")
    df.add_argument("--rpc-b", default=None, help="RPC for CONTRACT_B (default: same as A)")
    df.add_argument("--json", action="store_true", help="machine-readable JSON output")
    df.add_argument("--exit-code", action="store_true",
                    help="exit with status 1 when the interfaces differ (for CI upgrade checks)")
    o = sub.add_parser("oracle", help="SEP-40 price feed health check (read-only)")
    o.add_argument("contract_id")
    o.add_argument("assets", nargs="+", help='symbols (BTC, ETH) or raw Asset JSON like {"Stellar":"C..."}')
    o.add_argument("--max-age", type=int, default=600, help="seconds before a price counts as STALE (exit 1)")
    o.add_argument("--min-ttl-days", type=float, default=None,
                   help="flag feeds whose expires() is fewer than N days away as EXPIRING (exit 1)")
    o.add_argument("--rpc", default=None)
    o.add_argument("--passphrase", default=None)
    o.add_argument("--json", action="store_true")
    w = sub.add_parser("watch", help="poll Trustless Work escrows and emit JSON change events (read-only)")
    w.add_argument("contract_id", nargs="+")
    w.add_argument("--state", default=None, help="JSON state file: changes are diffed against it across runs")
    w.add_argument("--once", action="store_true", help="one poll, then exit (cron/CI)")
    w.add_argument("--interval", type=float, default=30.0)
    w.add_argument("--webhook", default=None, help="POST each change event as JSON to URL")
    w.add_argument("--exit-on", default=None, help="exit 10 on a change of this kind (any, approved, released, disputed, ...)")
    w.add_argument("--rpc", default=None)
    w.add_argument("--passphrase", default=None)
    dc = sub.add_parser("discover", help="list Trustless Work escrows with recent activity (read-only)")
    dc.add_argument("--back", type=int, default=115000, help="ledgers to look back (~5 s each; RPC keeps ~7 days)")
    dc.add_argument("--limit", type=int, default=20)
    dc.add_argument("--rpc", default=None)
    dc.add_argument("--json", action="store_true")
    es = sub.add_parser("escrow", help="Trustless Work escrow milestone board (read-only)")
    es.add_argument("contract_id")
    es.add_argument("--rpc", default=None)
    es.add_argument("--passphrase", default=None)
    es.add_argument("--json", action="store_true")
    es.add_argument("--oracle", default=None, help="SEP-40 feed (e.g. Reflector) to value milestones in its base asset")
    es.add_argument("--oracle-network", choices=sorted(NETWORKS), default=None, help="network of the --oracle feed")
    for p in (d, e, c, df, o, es, dc, w):
        p.add_argument("--network", choices=sorted(NETWORKS), default="testnet")
    a = ap.parse_args(argv)
    rpc0, pp0 = NETWORKS[a.network]
    a.rpc = a.rpc or rpc0
    if a.cmd in ("call", "oracle", "escrow", "watch"):
        a.passphrase = a.passphrase or pp0
    if a.cmd == "watch":
        return watch(a.contract_id, a.rpc, a.passphrase, a.state, a.once, a.interval, a.webhook, a.exit_on)
    if a.cmd == "discover":
        import json
        rows = discover(a.rpc, a.back, a.limit)
        if a.json:
            print(json.dumps(rows, indent=2))
        else:
            for x in rows:
                ks = ", ".join(f"{k.replace('tw_', '')} {n}" for k, n in sorted(x["kinds"].items()))
                print(f'{x["contract"]}  {x["events"]:3} events  last ledger {x["last_ledger"]}  ({ks})')
            if not rows:
                print("no Trustless Work escrow events in that window")
        return 0
    if a.cmd == "escrow":
        import json
        r = escrow(a.contract_id, a.rpc, a.passphrase)
        if a.oracle:
            orpc, opp = NETWORKS[a.oracle_network] if a.oracle_network else (a.rpc, a.passphrase)
            q = oracle(a.oracle, orpc, opp, [r["symbol"]], max_age=10 ** 9)["prices"][0]
            r["unit_price"] = q["price"]
            try:
                b = call(a.oracle, orpc, "base", [], opp)
                r["value_unit"] = str(b[-1] if isinstance(b, list) else b)
            except Exception:
                r["value_unit"] = "base"
            for m in r["milestones"]:
                m["value"] = None if q["price"] is None else m["amount"] * q["price"]
        if a.json:
            print(json.dumps(r, indent=2))
            return 0
        print(f'{r["title"]}  ({r["engagement_id"]})  token {r["symbol"] or r["token"]}')
        for m in r["milestones"]:
            val = f'  (~{m["value"]:,.2f} {r["value_unit"]})' if m.get("value") is not None else ""
            amt = "-" if m["amount"] is None else f'{m["amount"]:,.2f}'
            print(f'  #{m["n"]}  {amt:>14}{val}  {m["state"]:9}  {(m["receiver"] or "-")[:6]}..{(m["receiver"] or "")[-4:]}  {m["description"][:60]}')
        print("  totals: " + ", ".join(f"{k} {v:,.2f}" for k, v in sorted(r["totals"].items())))
        return 0
    if a.cmd == "oracle":
        import json
        r = oracle(a.contract_id, a.rpc, a.passphrase, a.assets, a.max_age, min_ttl_days=a.min_ttl_days)
        if a.json:
            print(json.dumps(r, indent=2))
        else:
            for x in r["prices"]:
                st = "STALE" if x["stale"] else ("EXPIRING" if x["expiring"] else "ok")
                pr = "no price" if x["price"] is None else f'{x["price"]:.6f}'
                age = "" if x["age_s"] is None else f'  age {x["age_s"]}s'
                ttl = "" if x["ttl_days"] is None else f'  expires in {x["ttl_days"]}d'
                print(f'{x["asset"]:10} {pr:>22}{age}{ttl}  {st}')
        return 1 if any(x["stale"] or x["expiring"] for x in r["prices"]) else 0
    if a.cmd == "call":
        import json
        print(json.dumps(call(a.contract_id, a.rpc, a.function, a.args, a.passphrase)))
        return 0
    if a.cmd == "docs":
        if a.json:
            import json
            print(json.dumps({cid: _items(docs(cid, a.rpc)) for cid in a.contract_id}, indent=2))
            return 0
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
            n = next((l[3:] for l in md.splitlines() if l.startswith("## Functions")), "")
            if not n and "(Stellar Asset Contract)" in md.splitlines()[0]:
                n = "Stellar Asset Contract (SEP-41 token)"
            index.append(f"- [{cid}]({cid}.{ext}) {n}")
        idx = "\n".join(index)
        with open(os.path.join(a.out, f"index.{ext}"), "w") as fh:
            fh.write(md_to_html(idx, "sorolens index") if a.html else idx + "\n")
        print(f"wrote {len(a.contract_id)} pages + index.{ext} to {a.out}")
    elif a.cmd == "diff":
        rpc_b = a.rpc_b or (NETWORKS[a.network_b][0] if a.network_b else None)
        if a.json:
            import json
            items = diff_items(a.contract_a, a.contract_b, a.rpc, rpc_b)
            print(json.dumps({"a": a.contract_a, "b": a.contract_b, "changes": items}, indent=2))
            return 1 if (a.exit_code and items) else 0
        out = diff(a.contract_a, a.contract_b, a.rpc, rpc_b)
        print(out)
        if a.exit_code and not out.endswith("No interface differences."):
            return 1
    elif a.cmd == "events":
        events(a.contract_id, a.rpc, a.back, a.follow, webhook=a.webhook, state=a.state)
    return 0


def main(argv=None):
    from stellar_sdk.exceptions import ContractInstanceNotFoundError

    try:
        return _main(argv)
    except ContractInstanceNotFoundError as ex:
        print(f"sorolens: {ex} Check the contract ID and --network (default: testnet); "
              "the instance entry may also be archived.", file=sys.stderr)
        return 2
    except ValueError as ex:
        # e.g. a mistyped contract ID: one line on stderr instead of a traceback
        print(f"sorolens: error: {ex}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
