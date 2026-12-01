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
