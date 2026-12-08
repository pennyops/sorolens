# sorolens

Read any deployed Soroban contract from its contract ID alone: no Rust toolchain, no local wasm.

## Install

    pip install git+https://github.com/pennyops/sorolens   # adds the sorolens command

or from a clone:

    python -m venv .venv && .venv/bin/pip install .

## 60-second tour (real mainnet output, Dec 8 2026)

![sorolens discover, escrow and oracle on Stellar mainnet](docs/tour.svg)

Find escrows with recent activity, open one, and check the price feed you'd value it with:

    $ sorolens discover --network mainnet --limit 2
    CAVAQJVTS2ELOTAFIFFWTBSY7GZTCDFHOKX7K2XKAMYJJZ7XMY7SY7HN    5 events  last ledger 65787676  (fund 1, init 1, ms_approve 1, ms_change 1, release 1)
    CCY4B3Y7G3ED3FZDVTNBEIKG74NI4STDCSVMFKKM3ZH3ARIIPWNZQT4I    6 events  last ledger 65784418  (dispute 1, ms_approve 1, ms_change 1, release 1, update 1, withdraw 1)

    $ sorolens escrow CCY4B3Y7G3ED3FZDVTNBEIKG74NI4STDCSVMFKKM3ZH3ARIIPWNZQT4I --network mainnet
    Stellar Builder Day İzmir: share your day on X  (stellar-builder-day-izmir-share-your-day-ywtztt)  token USDC
      #0            0.00  DISPUTED   GBZUBT..NTFN  campaign close · stellar-builder-day-izmir-share-your-day-yw
      #1           10.00  released   GC5NWN..IQN5  si68js6y https://x.com/emresensoy/status/2125953344589967485
      totals: DISPUTED 0.00, released 10.00

    $ sorolens oracle CAFJZQWSED6YAWZU3GWRTOCNPPCGBN32L7QV43XX5LZLFTK6JLN34DLN BTC XLM --network mainnet --min-ttl-days 60
    BTC                  47212.318615  age 320s  expires in 50.1d  EXPIRING
    XLM                      0.123064  age 320s  expires in 50.1d  EXPIRING

Everything is read-only: sorolens never signs or submits a transaction.

## Commands

    python sorolens.py docs <CONTRACT_ID> [--rpc URL]

Markdown interface docs built from the contract's on-chain spec: functions with typed
arguments and return types, structs, unions, enums, error codes and events. Doc comments
from the Rust source are kept, including struct field docs and error-case docs.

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

`--json` prints `{contract_id: {"Section/name": "signature"}}` instead, for scripts and other tools.

Several IDs at once: `python sorolens.py docs C1... C2... --out site/ [--html]` writes one page per
contract plus an index page.

Default RPC: Stellar testnet (https://soroban-testnet.stellar.org).

    python sorolens.py call <CONTRACT_ID> <FUNCTION> [ARGS...] [--rpc URL] [--passphrase P]

Read-only simulation (nothing is signed or submitted). Arguments are converted using the
function's spec types (u32..i128, bool, string, symbol, address, hex bytes); the result is
printed as JSON. Example: `call C... list 0 1`.

Complex types are passed as JSON and converted recursively from the spec:
Vec/tuple -> JSON array, Map -> object, Option -> `null` or the value, BytesN -> hex string,
struct -> object with field names, enum -> case name or number, union -> `"Case"`,
`{"Case": [values]}`, `{"Case": value}` or `["Case", values...]` (the form `call` itself prints, so output
can be pasted back in). Wrong value counts give a clear error. Examples:

    call CAFJZQWSED6YAWZU3GWRTOCNPPCGBN32L7QV43XX5LZLFTK6JLN34DLN lastprice '{"Other":"BTC"}' --network mainnet   # Reflector oracle

    call C... is_frozen '["<64 hex chars>"]'
    call C... find_round <64 hex> 1700000000 AtOrBefore
    # union argument: a bare case name, a quoted string, or {"Case": [values]}
    call CBDDBO5YU3MERDJ7LFA5RIXFORW5HI3NKMK67TG5TPO5QT64M5GUWGWU get_reporters RealTestnet
    ["GBN2RF...", "GBWXKN..."]

    python sorolens.py diff <CONTRACT_A> <CONTRACT_B> [--network N] [--network-b N | --rpc-b URL] [--json] [--exit-code]

Compare two deployed interfaces (e.g. the old and new contract after an upgrade). Lines are
`+ added`, `- removed` or `~ changed` per function, struct, union, enum, error code and event.
With `--exit-code` the command exits 1 when the interfaces differ (like `git diff --exit-code`),
so a CI job can fail when an upgrade changes the public interface unexpectedly.
`--network-b` / `--rpc-b` put CONTRACT_B on another network, e.g. check that the mainnet deploy
matches the testnet build: `diff <TESTNET_ID> <MAINNET_ID> --network-b mainnet --exit-code`.
`--json` prints `{"a", "b", "changes": [{"change", "item", "a", "b"}]}` for scripts.

Example CI step (fail the job if the mainnet deploy drifts from the testnet build):

    - run: pip install git+https://github.com/pennyops/sorolens
    - run: sorolens diff "$TESTNET_ID" "$MAINNET_ID" --network-b mainnet --exit-code

    python sorolens.py oracle <SEP-40 CONTRACT> ASSET... [--max-age 600] [--min-ttl-days N] [--json] [--network N]

Price-feed health check for any SEP-40 oracle (e.g. Reflector). Reads `decimals()` and
`lastprice(asset)` for each asset (`BTC`, `XLM`, or raw Asset JSON like `{"Stellar":"C..."}`),
prints the human price (price / 10^decimals) and its age, and marks it STALE when older than
`--max-age` seconds. Exits 1 if any price is stale or missing, so it works as a cron/CI monitor
for apps that depend on the feed:

    python sorolens.py oracle CAFJZQWSED6YAWZU3GWRTOCNPPCGBN32L7QV43XX5LZLFTK6JLN34DLN BTC XLM --network mainnet
    BTC              43571.376615  age 265s  ok
    XLM                  0.113803  age 265s  ok

Reflector feeds also publish `expires(asset)`: the time the feed stops being retained. sorolens
shows it as `expires in Nd`, and `--min-ttl-days N` marks a feed EXPIRING (exit 1) once that's fewer
than N days away. A feed whose retention lapses fails quietly, so that's worth a weekly cron check:

    python sorolens.py oracle CAFJZQWSED6YAWZU3GWRTOCNPPCGBN32L7QV43XX5LZLFTK6JLN34DLN BTC XLM --network mainnet --min-ttl-days 60
    BTC                  47212.318615  age 320s  expires in 50.1d  EXPIRING
    XLM                      0.123064  age 320s  expires in 50.1d  EXPIRING

    python sorolens.py watch <ESCROW>... [--state FILE] [--once] [--interval 30] [--exit-on KIND] [--webhook URL] [--network N]

Polls Trustless Work escrows and prints one JSON line per change: `milestone.approved`, `.released`,
`.disputed`, `.dispute_resolved`, `.added`, `.removed`, `.status_changed`, and `escrow.completed`. The
first run against a new `--state` file prints `escrow.baseline`, and later runs report only what changed
since then. `--webhook` POSTs each event. `--once --exit-on disputed` exits 10 when a dispute appears, so
cron or CI can alert on it:

    sorolens watch CCY4B3Y7G3ED3FZDVTNBEIKG74NI4STDCSVMFKKM3ZH3ARIIPWNZQT4I --network mainnet --once --state esc.json --exit-on disputed || notify

For alerts without a server, [examples/watch-escrow.yml](examples/watch-escrow.yml) is a GitHub Actions
workflow that runs `watch --once` every 15 minutes, keeps the state file in the Actions cache, and fails
the run (so GitHub emails you) when a milestone is disputed. Set a repo variable `ESCROWS` to your escrow IDs.
It runs live in [pennyops/sorolens-watch-demo](https://github.com/pennyops/sorolens-watch-demo/actions) against a mainnet escrow
(hourly; the first run records a baseline, later runs restore the state from the cache and print only changes).

    python sorolens.py discover [--back LEDGERS] [--limit N] [--json] [--network N]

Lists Trustless Work escrows that emitted events in the last `--back` ledgers (default 115,000, about
the RPC's ~7-day event retention), newest first, with event counts by kind. It pages through
`getEvents` with the 12 `tw_*` event names, split across filters because RPC allows 5 topics each.
Use it to find an escrow ID to pass to `escrow`:

    python sorolens.py discover --network mainnet --limit 3
    CAVAQJVTS2ELOTAFIFFWTBSY7GZTCDFHOKX7K2XKAMYJJZ7XMY7SY7HN    5 events  last ledger 65787676  (fund 1, init 1, ms_approve 1, ms_change 1, release 1)
    CCY4B3Y7G3ED3FZDVTNBEIKG74NI4STDCSVMFKKM3ZH3ARIIPWNZQT4I    6 events  last ledger 65784418  (dispute 1, ms_approve 1, ms_change 1, release 1, update 1, withdraw 1)
    CDVBZZLBY26EZNX6I2PQNOSJSZQZ3WMGW4TYTV7OLCICY3NRP5CR5O5Y    5 events  last ledger 65771789  (fund 1, init 1, ms_approve 1, ms_change 1, release 1)

    python sorolens.py escrow <TRUSTLESS WORK ESCROW CONTRACT> [--json] [--network N]

Terminal status board for a Trustless Work escrow (`get_escrow`); for a web view use Trustless Work's own
[Escrow Viewer](https://github.com/Trustless-Work/trustlesswork-viewer). sorolens adds `--json` for scripts and CI: one line per milestone with
amount (token decimals and symbol read from the escrow's trustline token), state
(open / approved / released / DISPUTED / resolved), receiver and description, plus totals by state. Add `--oracle <SEP-40 feed> [--oracle-network mainnet]` to value each milestone in the feed's base
asset, e.g. USD via Reflector (Trustless Work + Reflector together):

    python sorolens.py escrow CADMJSOMBSHUW2LMETBUOVH2CSVY3EDISY4V7UMH7TDU2LE5XRCEULAG
    Nirium Decision Layer — Testnet Proof  (nirium-decision-layer-proof-2026-10-10)  token USDC
      #0            1.00  released   GC7FWE..TJ5Y  ALLOW case — evidence hash matches, ...
      #1            1.00  open       GD62WF..AFB4  DENY case — tampered evidence, ...
      #2            1.00  released   GD62WF..AFB4  spare — reserved for the next test
      totals: open 1.00, released 2.00

Networks: `--network testnet` (default) or `--network mainnet` (public RPC
https://mainnet.sorobanrpc.com; any other RPC via `--rpc URL`).

Stellar Asset Contracts (wrapped classic assets like USDC) have no Wasm spec; sorolens
recognises them and offers the read-only token interface:

    python sorolens.py call CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75 symbol --network mainnet
    "USDC"

## JSON outputs (for scripts)

| Command | Output |
|---|---|
| `docs ID... --json` | `{contract_id: {"Section/name": "signature"}}` |
| `diff A B --json` | `{"a", "b", "changes": [{"change": "added/removed/changed", "item", "a", "b"}]}` |
| `call ID fn args...` | the decoded return value as JSON |
| `oracle ID ASSET... --json` | `{"contract", "decimals", "max_age", "min_ttl_days", "prices": [{"asset", "price", "timestamp", "age_s", "stale", "expires", "ttl_days", "expiring"}]}` |
| `escrow ID --json` | `{"contract", "title", "engagement_id", "token", "symbol", "decimals", "milestones": [{"n", "amount", "state", "receiver", "description"}], "totals"}` |
| `events ID` | one JSON object per line: `{"ledger", "tx", "topics", "value", "named"?}` (`named` = fields labelled from the contract's event spec, or SEP-41 for SACs); `--webhook URL` POSTs the same objects |

## Roadmap


- Publish to PyPI (the package already installs locally with `pip install .` and gives a `sorolens` command).
- Tests: offline unit tests run anywhere; `SOROLENS_LIVE=1 python -m pytest tests` also runs live checks
  against the mainnet USDC Stellar Asset Contract (read-only). CI: GitHub Actions runs the offline tests on every push (.github/workflows/tests.yml).

Scope note: build window work (Dec 8-20) focuses on pinned-testnet integration tests and a hosted docs demo;
everything listed under Commands already works today against testnet and mainnet.

## History

The first prototype of sorolens was written in late November 2026, before the
Build Your Bridge hackathon build period (Dec 8-20). The commit history shows
what existed before the hackathon and what was added during it.

## License

MIT, see LICENSE.
