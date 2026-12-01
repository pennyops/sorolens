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
