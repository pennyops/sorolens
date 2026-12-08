"""Offline tests (no RPC): run with `python -m pytest tests` from the project root."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sorolens  # noqa: E402

MD_A = """# Contract `CA`

## Functions (2)
- `get(id: u32) -> u64`
- `set(id: u32, v: u64) -> ()`

## Enums (1)
- `enum Bound { AtOrBefore = 0, AtOrAfter = 1 }`
"""
MD_B = MD_A.replace("- `set(id: u32, v: u64) -> ()`\n", "- `set(id: u32, v: i128) -> ()`\n- `reset() -> ()`\n")


def test_items_keys():
    it = sorolens._items(MD_A)
    assert set(it) == {"Functions/get", "Functions/set", "Enums/Bound"}


def test_diff_detects_changes(monkeypatch):
    monkeypatch.setattr(sorolens, "docs", lambda cid, rpc: MD_A if cid == "A" else MD_B)
    out = sorolens.diff("A", "B", None)
    assert "+ added    Functions/reset" in out
    assert "~ changed  Functions/set" in out
    assert "Functions/get" not in out


def test_diff_identical(monkeypatch):
    monkeypatch.setattr(sorolens, "docs", lambda cid, rpc: MD_A)
    assert "No interface differences." in sorolens.diff("A", "A", None)


def test_html_links_and_escaping():
    h = sorolens.md_to_html("- [CX](CX.html) <b>", "t")
    assert '<a href="CX.html">CX</a>' in h
    assert "&lt;b&gt;" in h


def test_post_sends_json(monkeypatch):
    import json
    import urllib.request
    sent = []

    class R:
        def read(self):
            return b"ok"

    def fake(req, timeout=10):
        sent.append((req.full_url, json.loads(req.data), req.headers.get("Content-type")))
        return R()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert sorolens._post("https://example.invalid/hook", {"event": "X", "n": 1})
    assert sent == [("https://example.invalid/hook", {"event": "X", "n": 1}, "application/json")]


def test_events_state_resume(monkeypatch, tmp_path):
    """--state: the cursor is saved after a page and used (no start_ledger) on the next run."""
    calls = []

    class Resp:
        def __init__(self, cur):
            self.events, self.cursor = [], cur

    class FakeServer:
        def __init__(self, rpc):
            pass

        def get_contract_spec(self, cid):
            raise RuntimeError("no spec")

        def get_latest_ledger(self):
            return type("L", (), {"sequence": 5000})()

        def get_events(self, **kw):
            calls.append(kw)
            return Resp("cur-%d" % len(calls))

    monkeypatch.setattr(sorolens, "SorobanServer", FakeServer)
    st = tmp_path / "cursor.txt"
    sorolens.events("C1", "rpc", 100, False, state=str(st))
    assert calls[0]["start_ledger"] == 4900 and st.read_text() == "cur-1"
    sorolens.events("C1", "rpc", 100, False, state=str(st))
    assert calls[1]["cursor"] == "cur-1" and "start_ledger" not in calls[1]
    assert st.read_text() == "cur-2"


def test_missing_contract_clean_error(monkeypatch, capsys):
    from stellar_sdk.exceptions import ContractInstanceNotFoundError

    def boom(cid, rpc):
        raise ContractInstanceNotFoundError("Contract instance ledger entry was not found: CX.")

    monkeypatch.setattr(sorolens, "docs", boom)
    assert sorolens.main(["docs", "CX"]) == 2
    assert "Check the contract ID" in capsys.readouterr().err


def test_multiline_doc_stays_in_list_item():
    md = "## Functions (1)\n- `f() -> ()`\n  line one\n  line two\n\n## Structs (0)"
    h = sorolens.md_to_html(md, "t")
    assert h.count("<ul>") == 1 and "line two" in h.split("</ul>")[0]


def test_doc_lines():
    assert sorolens._doc_lines(b"a\n\n b ") == ["  a", "  b"]
    assert sorolens._doc_lines(None) == []


def test_diff_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(sorolens, "docs", lambda cid, rpc: MD_A if cid == "A" else MD_B)
    assert sorolens.main(["diff", "A", "B", "--exit-code"]) == 1
    assert sorolens.main(["diff", "A", "A", "--exit-code"]) == 0
    assert sorolens.main(["diff", "A", "B"]) == 0


def test_diff_cross_network(monkeypatch):
    seen = []
    def fake(cid, rpc):
        seen.append((cid, rpc))
        return MD_A
    monkeypatch.setattr(sorolens, "docs", fake)
    assert sorolens.main(["diff", "A", "B", "--network", "testnet", "--network-b", "mainnet"]) == 0
    assert seen == [("A", sorolens.NETWORKS["testnet"][0]), ("B", sorolens.NETWORKS["mainnet"][0])]


def test_items_sac_without_section():
    md = "# Contract `CX` (Stellar Asset Contract)\n\nBuilt-in token.\n- `balance(id: address)`\n- write: transfer"
    assert sorolens._items(md) == {"Functions/balance": "balance(id: address)"}


def test_diff_json(monkeypatch, capsys):
    import json
    monkeypatch.setattr(sorolens, "docs", lambda cid, rpc: MD_A if cid == "A" else MD_B)
    assert sorolens.main(["diff", "A", "B", "--json", "--exit-code"]) == 1
    d = json.loads(capsys.readouterr().out)
    ch = {c["item"]: c["change"] for c in d["changes"]}
    assert ch == {"Functions/reset": "added", "Functions/set": "changed"}
    assert sorolens.main(["diff", "A", "A", "--json", "--exit-code"]) == 0


def test_docs_json(monkeypatch, capsys):
    import json
    monkeypatch.setattr(sorolens, "docs", lambda cid, rpc: MD_A)
    assert sorolens.main(["docs", "A", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["A"]["Functions/get"] == "get(id: u32) -> u64"


def _fake_reflector(monkeypatch):
    """Serve the saved Reflector oracle spec and capture the args `call` would simulate with."""
    from stellar_sdk.sep.contract_spec import ContractSpec

    spec = ContractSpec.from_xdr_bytes(open(os.path.join(os.path.dirname(__file__), "fixtures", "reflector_spec.xdr"), "rb").read())
    seen = []

    class Server:
        def __init__(self, rpc):
            pass

        def get_contract_spec(self, cid):
            return spec

    class Client:
        def __init__(self, *a):
            pass

        def invoke(self, fn, params, simulate=True):
            seen.append(params)

            class R:
                def result(self):
                    from stellar_sdk import scval
                    return scval.to_void()
            return R()

    import stellar_sdk.contract
    monkeypatch.setattr(sorolens, "SorobanServer", Server)
    monkeypatch.setattr(stellar_sdk.contract, "ContractClient", Client)
    return seen


def test_call_union_arg_forms_offline(monkeypatch):
    import pytest
    seen = _fake_reflector(monkeypatch)
    for form in ('{"Other": "BTC"}', '["Other", "BTC"]', '{"Other": ["BTC"]}'):
        sorolens.call("CX", "rpc", "lastprice", [form], "pass")
    xdrs = [p[0].to_xdr() for p in seen]
    assert len(set(xdrs)) == 1  # all three forms encode the same Asset::Other(BTC)
    from stellar_sdk import scval
    assert scval.to_native(seen[0][0]) == ["Other", "BTC"]
    for bad, msg in (('"Other"', "takes 1 value"), ('{"Other": ["BTC", "ETH"]}', "takes 1 value"),
                     ('{"Nope": "x"}', "no case"), ("5", "expected")):
        with pytest.raises(SystemExit, match=msg):
            sorolens.call("CX", "rpc", "lastprice", [bad], "pass")


def test_events_pages_past_empty_scan_windows(monkeypatch, capsys):
    """Public RPCs return empty pages for event-less ledger slices; keep paging until the cursor reaches the tip."""
    from stellar_sdk import scval
    tip = 1000
    ev = type("E", (), {"ledger": 950, "transaction_hash": "ab", "topic": [scval.to_symbol("tw_fund").to_xdr()],
                        "value": scval.to_uint32(7).to_xdr()})()
    pages = [([], 800), ([ev], 960), ([], tip)]  # empty first slice, event in the 2nd, caught up in the 3rd
    calls = []

    class FakeServer:
        def __init__(self, rpc):
            pass

        def get_contract_spec(self, cid):
            raise RuntimeError("no spec")

        def get_latest_ledger(self):
            return type("L", (), {"sequence": tip})()

        def get_events(self, **kw):
            evs, led = pages[len(calls)]
            calls.append(kw)
            return type("R", (), {"events": evs, "cursor": "%019d-4294967295" % ((led << 32) | 0xFFFFFFFF),
                                  "latest_ledger": tip})()

    monkeypatch.setattr(sorolens, "SorobanServer", FakeServer)
    sorolens.events("C1", "rpc", 500, False)
    assert len(calls) == 3
    assert '"tw_fund"' in capsys.readouterr().out


def test_cursor_ledger():
    assert sorolens._cursor_ledger("0282179871038242815-4294967295") == 282179871038242815 >> 32
    assert sorolens._cursor_ledger(None) is None and sorolens._cursor_ledger("x") is None


def test_oracle_age_and_stale(monkeypatch):
    import sorolens as sl
    fake = {"decimals": 14, "lastprice": {"price": "4357939691244356990", "timestamp": 1000}}
    monkeypatch.setattr(sl, "call", lambda cid, rpc, fn, args, pp: fake[fn] if fn == "decimals" or args != ['{"Other":"NONE"}'] else None)
    r = sl.oracle("C", "rpc", "pp", ["BTC", "NONE"], max_age=600, now=1300)
    btc, none = r["prices"]
    assert r["decimals"] == 14 and abs(btc["price"] - 43579.39691244357) < 1e-6
    assert btc["age_s"] == 300 and btc["stale"] is False
    assert none["price"] is None and none["stale"] is True
    assert sl.oracle("C", "rpc", "pp", ["BTC"], max_age=100, now=1300)["prices"][0]["stale"] is True


def test_escrow_board(monkeypatch):
    import sorolens as sl
    esc = {"title": "T", "engagement_id": "E", "trustline": {"address": "CTOK"}, "milestones": [
        {"amount": 10000000, "receiver": "GAAAAAAAAAAA", "description": "a", "flags": {"approved": True, "released": True, "disputed": False, "resolved": False}},
        {"amount": 25000000, "receiver": "GBBBBBBBBBBB", "description": "b", "flags": {"approved": False, "released": False, "disputed": False, "resolved": False}},
        {"amount": 5000000, "receiver": "GCCCCCCCCCCC", "description": "c", "flags": {"approved": True, "released": False, "disputed": True, "resolved": False}}]}
    monkeypatch.setattr(sl, "call", lambda cid, rpc, fn, args, pp: {"get_escrow": esc, "decimals": 7, "symbol": "USDC"}[fn])
    r = sl.escrow("C", "rpc", "pp")
    assert [m["state"] for m in r["milestones"]] == ["released", "open", "DISPUTED"]
    assert r["totals"] == {"released": 1.0, "open": 2.5, "DISPUTED": 0.5} and r["symbol"] == "USDC"


def test_escrow_oracle_cli(monkeypatch, capsys):
    import sorolens as sl
    esc = {"title": "T", "engagement_id": "E", "trustline": {"address": "CTOK"}, "milestones": [
        {"amount": 20000000, "receiver": "GAAAAAAAAAAA", "description": "a", "flags": {"approved": False, "released": False, "disputed": False, "resolved": False}}]}
    vals = {"get_escrow": esc, "symbol": "EURC", "base": ["Other", "USD"],
            "lastprice": {"price": str(108 * 10 ** 12), "timestamp": 1}}
    monkeypatch.setattr(sl, "call", lambda cid, rpc, fn, args, pp: (14 if cid == "CFEED" else 7) if fn == "decimals" else vals[fn])
    assert sl._main(["escrow", "CESC", "--oracle", "CFEED", "--oracle-network", "mainnet"]) == 0
    out = capsys.readouterr().out
    assert "(~2.16 USD)" in out and "open" in out


def test_escrow_single_release(monkeypatch):
    import sorolens as sl
    esc = {"title": "S", "engagement_id": "E", "amount": 10000000000, "trustline": {"address": "CTOK"},
           "roles": {"receiver": "GRECEIVERXXXXX"},
           "milestones": [{"description": "a", "status": "pending", "approved": False}]}
    monkeypatch.setattr(sl, "call", lambda cid, rpc, fn, args, pp: {"get_escrow": esc, "decimals": 7, "symbol": "USDC"}[fn])
    r = sl.escrow("C", "rpc", "pp")
    m = r["milestones"][0]
    assert m["amount"] is None and m["state"] == "open" and m["receiver"] == "GRECEIVERXXXXX"
    assert r["totals"] == {"escrow_amount": 1000.0}


def test_invalid_contract_id_is_one_line_error(capsys):
    rc = sorolens.main(["docs", "CBADID"])
    err = capsys.readouterr().err
    assert rc == 2
    assert err.startswith("sorolens: error: ") and "CBADID" in err
    assert "Traceback" not in err


def test_oracle_expires_ttl(monkeypatch):
    import sorolens as sl
    day = 86400
    fake = {"decimals": 14, "lastprice": {"price": "100000000000000", "timestamp": 1000}, "expires": 1000 + 10 * day}
    monkeypatch.setattr(sl, "call", lambda cid, rpc, fn, args, pp: fake[fn])
    r = sl.oracle("C", "rpc", "pp", ["BTC"], now=1000)
    x = r["prices"][0]
    assert x["expires"] == 1000 + 10 * day and x["ttl_days"] == 10.0 and x["expiring"] is False
    assert sl.oracle("C", "rpc", "pp", ["BTC"], now=1000, min_ttl_days=30)["prices"][0]["expiring"] is True


def test_oracle_without_expires(monkeypatch):
    import sorolens as sl
    seen = []

    def fake(cid, rpc, fn, args, pp):
        seen.append(fn)
        if fn == "expires":
            raise RuntimeError("no such function")
        return {"decimals": 7, "lastprice": {"price": "10000000", "timestamp": 50}}[fn]
    monkeypatch.setattr(sl, "call", fake)
    r = sl.oracle("C", "rpc", "pp", ["A", "B"], now=60, min_ttl_days=5)
    assert all(x["expires"] is None and x["expiring"] is False for x in r["prices"])
    assert seen.count("expires") == 1


def test_discover_pages_and_sorts():
    import sorolens as sl
    from stellar_sdk import scval
    t = lambda k: [scval.to_symbol(k).to_xdr()]
    pages = {None: {"events": [{"contractId": "CA", "ledger": 100, "topic": t("tw_init")},
                               {"contractId": "CB", "ledger": 105, "topic": t("tw_fund")}], "cursor": "c1"},
             "c1": {"events": [{"contractId": "CA", "ledger": 120, "topic": t("tw_release")}], "cursor": "c2"},
             "c2": {"events": [], "cursor": "c2"}}
    calls = []

    def q(m, p):
        calls.append((m, p))
        if m == "getLatestLedger":
            return {"sequence": 1000}
        assert all(len(f["topics"]) <= 5 for f in p["filters"])
        return pages[p["pagination"].get("cursor")]
    rows = sl.discover("rpc", back=500, limit=10, q=q)
    assert [r["contract"] for r in rows] == ["CA", "CB"]
    assert rows[0]["events"] == 2 and rows[0]["last_ledger"] == 120
    assert rows[0]["kinds"] == {"tw_init": 1, "tw_release": 1}
    assert calls[1][1]["startLedger"] == 500
    assert sl.discover("rpc", back=500, limit=1, q=q)[0]["contract"] == "CA"


def test_discover_keeps_paging_past_empty_page():
    # testnet RPC returns empty pages that still carry an advancing cursor; discovery must not stop there
    import sorolens as sl
    from stellar_sdk import scval
    t = lambda k: [scval.to_symbol(k).to_xdr()]
    pages = {None: {"events": [], "cursor": "c1"},
             "c1": {"events": [], "cursor": "c2"},
             "c2": {"events": [{"contractId": "CA", "ledger": 900, "topic": t("tw_init")}], "cursor": "c3"},
             "c3": {"events": [], "cursor": "c3"}}

    def q(m, p):
        if m == "getLatestLedger":
            return {"sequence": 1000}
        return pages[p["pagination"].get("cursor")]
    assert [r["contract"] for r in sl.discover("rpc", back=500, q=q)] == ["CA"]


def test_single_release_escrow_flags_apply_to_milestones():
    # single-release escrows keep released/disputed on the escrow, not on each milestone
    import sorolens as sl
    e = {"amount": 105600000, "title": "t", "flags": {"disputed": False, "released": True, "resolved": False},
         "milestones": [{"approved": True, "description": "d", "status": "completed"}], "roles": {"receiver": "G"}}
    orig = sl.call
    sl.call = lambda *a, **k: e
    try:
        b = sl.escrow("C", "rpc", "pp")
    finally:
        sl.call = orig
    assert b["milestones"][0]["state"] == "released"
    assert b["totals"]["escrow_amount"] == 10.56


def test_escrow_changes():
    import sorolens as sl
    b = lambda *st: {"contract": "C", "milestones": [{"n": i, "state": x} for i, x in enumerate(st)]}
    assert sl.escrow_changes(None, b("open"))[0]["type"] == "escrow.baseline"
    assert sl.escrow_changes(b("open", "open"), b("open", "open")) == []
    ev = sl.escrow_changes(b("open", "approved"), b("approved", "DISPUTED"))
    assert [(e["type"], e["milestone"]) for e in ev] == [("milestone.approved", 0), ("milestone.disputed", 1)]
    ev = sl.escrow_changes(b("approved", "DISPUTED"), b("released", "resolved", "open"))
    assert [e["type"] for e in ev] == ["milestone.released", "milestone.dispute_resolved", "milestone.added"]
    assert [e["type"] for e in sl.escrow_changes(b("approved", "resolved"), b("released", "resolved"))][-1] == "escrow.completed"


def test_watch_state_and_exit(monkeypatch, tmp_path):
    import json
    import sorolens as sl
    boards = [["open"], ["DISPUTED"]]
    monkeypatch.setattr(sl, "escrow", lambda cid, rpc, pp: {"contract": cid, "milestones": [{"n": 0, "state": boards[0][0]}]})
    out = []
    f = str(tmp_path / "s.json")
    assert sl.watch(["C"], "rpc", "pp", state=f, once=True, exit_on="disputed", emit=out.append) == 0
    assert json.loads(out[0])["type"] == "escrow.baseline"
    boards.pop(0)
    assert sl.watch(["C"], "rpc", "pp", state=f, once=True, exit_on="disputed", emit=out.append) == 10
    assert json.loads(out[1])["type"] == "milestone.disputed"
