# sorolens

Read any deployed Soroban contract from its contract ID alone: no Rust toolchain, no local wasm.

## Install

    python -m venv .venv && .venv/bin/pip install .   # adds the sorolens command

## Commands

    python sorolens.py docs <CONTRACT_ID> [--rpc URL]

Markdown interface docs built from the contract's on-chain spec: functions with typed
arguments and return types, doc comments, structs, error codes and events.

    python sorolens.py events <CONTRACT_ID> [--back N] [--follow] [--rpc URL]

Contract events as JSON lines. Topics and data are decoded to plain values (addresses as
strkeys, bytes as hex, big integers as strings). When the contract's spec declares its
events, each line also gets a `named` object with labeled fields
(e.g. `{"event": "FeedUpdated", "data_id": ..., "answer": ...}`).
`--follow` keeps polling for new events; pipe to `jq`, or add `--webhook URL` to POST each
decoded event as JSON (3 tries with backoff; failures go to stderr and the tail keeps running).
Add `--state cursor.txt` to resume after a restart: the RPC cursor is saved (atomically) after
each page, and the next run continues from it instead of re-reading `--back` ledgers.

Add `--html` for a standalone HTML page (inline CSS, no external assets):
`python sorolens.py docs <CONTRACT_ID> --html > contract.html`

Several IDs at once: `python sorolens.py docs C1... C2... --out site/ [--html]` writes one page per
contract plus an index page.

Default RPC: Stellar testnet (https://soroban-testnet.stellar.org).

    python sorolens.py call <CONTRACT_ID> <FUNCTION> [ARGS...] [--rpc URL] [--passphrase P]

Read-only simulation (nothing is signed or submitted). Arguments are converted using the
function's spec types (u32..i128, bool, string, symbol, address, hex bytes); the result is
printed as JSON. Example: `call C... list 0 1`.

Complex types are passed as JSON and converted recursively from the spec:
Vec/tuple -> JSON array, Map -> object, Option -> `null` or the value, BytesN -> hex string,
struct -> object with field names, enum -> case name or number, union -> `"Case"` or
`{"Case": [values]}`. Examples:

    call C... is_frozen '["<64 hex chars>"]'
    call C... find_round <64 hex> 1700000000 AtOrBefore
    # union argument: a bare case name, a quoted string, or {"Case": [values]}
    call CBDDBO5YU3MERDJ7LFA5RIXFORW5HI3NKMK67TG5TPO5QT64M5GUWGWU get_reporters RealTestnet
    ["GBN2RF...", "GBWXKN..."]

    python sorolens.py diff <CONTRACT_A> <CONTRACT_B> [--network N]

Compare two deployed interfaces (e.g. the old and new contract after an upgrade). Lines are
`+ added`, `- removed` or `~ changed` per function, struct, union, enum, error code and event.

Networks: `--network testnet` (default) or `--network mainnet` (public RPC
https://mainnet.sorobanrpc.com; any other RPC via `--rpc URL`).

Stellar Asset Contracts (wrapped classic assets like USDC) have no Wasm spec; sorolens
recognises them and offers the read-only token interface:

    python sorolens.py call CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75 symbol --network mainnet
    "USDC"

## Roadmap


- Publish to PyPI (the package already installs locally with `pip install .` and gives a `sorolens` command).
- Tests against pinned testnet fixtures, so spec decoding is checked in CI.

Scope note: build window work (Dec 8-20) focuses on pinned-testnet integration tests and a hosted docs demo;
everything listed under Commands already works today against testnet and mainnet.

## History

The first prototype of sorolens was written in late November 2026, before the
Build Your Bridge hackathon build period (Dec 8-20). The commit history shows
what existed before the hackathon and what was added during it.

## License

MIT, see LICENSE.
