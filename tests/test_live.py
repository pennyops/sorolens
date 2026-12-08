"""Live integration tests against public RPCs. Skipped unless SOROLENS_LIVE=1.

Pinned to the mainnet USDC Stellar Asset Contract, which never resets (testnet is wiped
periodically, so testnet contract IDs are not stable). Everything here is read-only
simulation: nothing is signed or submitted.

    SOROLENS_LIVE=1 python -m pytest -q tests/test_live.py
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sorolens  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("SOROLENS_LIVE") != "1", reason="set SOROLENS_LIVE=1 to hit the network")

USDC_SAC = "CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75"
RPC, PASS = sorolens.NETWORKS["mainnet"]


def test_docs_sac_lists_token_interface():
    md = sorolens.docs(USDC_SAC, RPC)
    assert USDC_SAC in md
    for fn in ("balance", "transfer", "decimals", "symbol"):
        assert fn in md


def test_call_sac_readonly():
    assert sorolens.call(USDC_SAC, RPC, "decimals", [], PASS) == 7
    assert "USDC" in str(sorolens.call(USDC_SAC, RPC, "symbol", [], PASS))


def test_cli_docs_out(tmp_path):
    rc = sorolens.main(["docs", USDC_SAC, "--network", "mainnet", "--html", "--out", str(tmp_path)])
    assert rc in (0, None)
    assert (tmp_path / f"{USDC_SAC}.html").exists()


REFLECTOR_CEX = "CAFJZQWSED6YAWZU3GWRTOCNPPCGBN32L7QV43XX5LZLFTK6JLN34DLN"  # Reflector SEP-40 oracle (mainnet, external CEX/DEX feed)


def test_call_union_arg_forms_match():
    """Asset is a union (Stellar(address) | Other(symbol)); every accepted input form must hit the same feed."""
    forms = [{"Other": "BTC"}, ["Other", "BTC"], {"Other": ["BTC"]}]
    got = [sorolens.call(REFLECTOR_CEX, RPC, "lastprice", [__import__("json").dumps(f)], PASS) for f in forms]
    assert got[0] and int(got[0]["price"]) > 0
    assert got[0] == got[1] == got[2]


def test_call_union_arity_error():
    with pytest.raises(SystemExit, match="takes 1 value"):
        sorolens.call(REFLECTOR_CEX, RPC, "lastprice", ['{"Other": ["BTC", "ETH"]}'], PASS)
