# lab-notebook-ledger

[![CI](https://github.com/VincenzoGranata/lab-notebook-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/VincenzoGranata/lab-notebook-ledger/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![Flask](https://img.shields.io/badge/flask-3.x-black)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/badge/lint-ruff-orange)](https://github.com/astral-sh/ruff)

A lightweight **Electronic Lab Notebook** where every entry, sample lot and
reviewer sign-off is written to an **append-only, SHA-256 hash-chained ledger**.
Anyone can re-verify the chain and see exactly which block was tampered with.
Experiments export to **FAIR** metadata: JSON-LD (schema.org `Dataset` with
PROV-O lineage) and an RO-Crate style zip.

It is meant for small labs, pilot plants and teaching settings that want
data integrity and traceability without a heavyweight LIMS.

## Features

- **Projects, experiments and entries** - protocol / observation / result entries
  with a Markdown body, version counter and attachment metadata (name, media type,
  size, checksum).
- **Samples and lots with lineage** - lots derive from any number of parent lots,
  so you can follow a material from raw ingredients through intermediate batches to
  packaged units, upstream or downstream.
- **Tamper-evident ledger** - each change becomes a block holding the hash of its
  canonical JSON content and the hash of the previous block.
- **Verification** - `GET /api/ledger/verify`, a web page and `flask --app lnl verify`
  recompute the whole chain, pinpoint the first broken block and also flag records
  that were edited directly in the database ("drift").
- **Daily Merkle roots** - one compact digest per day, ready for external anchoring.
- **Reviewer sign-off** - reviewers sign entries (HMAC over the content hash); the
  signature is stored in the ledger and the entry becomes read-only.
- **FAIR export** - JSON-LD and RO-Crate-like zip per experiment.
- **Session auth with roles** - `researcher` and `reviewer`.
- **REST JSON API + server-rendered UI** - plain Jinja templates and a single small
  stylesheet, no front-end build step.
- **SQLite by default, PostgreSQL** via `DATABASE_URL`.

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        B[Browser]
        C[Scripts / instruments]
        CLI[flask CLI]
    end
    subgraph App[Flask application]
        W[web blueprint<br/>Jinja templates]
        A[api blueprint<br/>JSON]
        AU[auth<br/>session + roles]
        S[services<br/>domain operations]
        L[ledger<br/>hash chain, verify, merkle]
        F[fair<br/>JSON-LD, RO-Crate]
    end
    DB[(SQLite / PostgreSQL)]
    X[(Optional external anchor<br/>timestamping / public chain)]

    B --> W
    C --> A
    CLI --> L
    W --> AU
    A --> AU
    W --> S
    A --> S
    A --> F
    S --> L
    S --> DB
    L --> DB
    F --> DB
    L -. daily merkle root .-> X
```

| Module | Responsibility |
|---|---|
| `lnl/models.py` | SQLAlchemy models |
| `lnl/services.py` | Domain operations; writes record + ledger block in one transaction |
| `lnl/ledger.py` | Canonical JSON, hashing, append, verification, Merkle roots |
| `lnl/fair.py` | JSON-LD and RO-Crate export |
| `lnl/api.py`, `lnl/web.py`, `lnl/auth.py` | HTTP layer |
| `lnl/cli.py` | `verify`, `merkle`, `seed`, `create-user` commands |

## Ledger design

Every state change that matters (entry created / updated / signed, lot created,
lot event) appends one block **in the same database transaction** as the record
itself, so the record and its ledger entry can never diverge on a crash.

```mermaid
flowchart LR
    G["Block 0<br/>prev = 000...0<br/>content_hash = H(payload0)<br/>block_hash = H(header0)"]
    B1["Block 1<br/>prev = block_hash0<br/>content_hash = H(payload1)<br/>block_hash = H(header1)"]
    B2["Block 2<br/>prev = block_hash1<br/>content_hash = H(payload2)<br/>block_hash = H(header2)"]
    BN["Block n<br/>..."]
    G --> B1 --> B2 --> BN
    B2 -. "day D blocks" .-> M["Merkle root(day D)"]
    B1 -.-> M
    M -. optional .-> T["RFC 3161 TSA / OpenTimestamps / public chain"]
```

**Block fields**

| Field | Meaning |
|---|---|
| `index` | Position in the chain, gap-free from 0 |
| `timestamp` | UTC ISO-8601, microsecond precision |
| `event` | `entry.created`, `entry.updated`, `entry.signed`, `lot.created`, `lot.event` |
| `subject_type`, `subject_id` | What the block is about |
| `actor` | Username that performed the action |
| `payload_json` | Canonical JSON snapshot of the content |
| `content_hash` | `SHA-256(canonical_json(payload))` |
| `prev_hash` | `block_hash` of the previous block (64 zeros for genesis) |
| `block_hash` | `SHA-256(canonical_json(header))`, header = all fields above except the payload |

*Canonical JSON* means sorted keys, no insignificant whitespace and UTF-8, so the
same content always produces the same bytes on any machine or database.

**Verification** walks the chain from genesis and, for each block, checks in order:

1. `index` equals its position - a deleted block shows up as a gap;
2. `prev_hash` equals the previous `block_hash` - catches reordering and re-hashed blocks;
3. the payload still hashes to `content_hash` - catches edited payloads;
4. the header still hashes to `block_hash` - catches edited actors, timestamps or hashes.

The first failing block is reported as `broken_index` with a human-readable reason.
Then every live entry and lot is compared with its latest ledger snapshot, which
catches edits made directly in the tables that bypass the ledger entirely.

```text
$ flask --app lnl verify
TAMPERING DETECTED
  broken block : #7
  reason       : payload does not match content_hash (payload altered)
```

**What the chain does and does not prove.** A hash chain is tamper-*evident*, not
tamper-*proof*: someone with write access to the database could rewrite the whole
chain from a given block onward. That is why the head hash and the daily Merkle
roots are useful outside the database.

### Anchoring the daily Merkle root (optional)

`flask --app lnl merkle` (or `GET /api/ledger/merkle`) prints one root per UTC day.
Publishing that 32-byte value somewhere you do not control fixes the history up to
that day. The application itself never needs network access; anchoring is an
operational step you can script, for example:

- **RFC 3161 timestamping authority** - send the root as a hash to a TSA
  (`openssl ts -query -digest <root> -sha256`) and store the signed token.
- **OpenTimestamps** - stamp a file containing the root; the proof is later
  upgraded to a Bitcoin block attestation.
- **Public blockchain** - put the root in an `OP_RETURN` output or a minimal
  smart-contract event on any public chain, and keep the transaction id.
- **Low tech** - email it to a mailing list, commit it to a public git repository
  or print it in the lab's paper logbook.

To prove later that a block existed on day D, recompute that day's Merkle root from
the stored block hashes and compare it with the anchored value.

## Data model

```mermaid
erDiagram
    USER ||--o{ EXPERIMENT : owns
    USER ||--o{ ENTRY : authors
    USER |o--o{ ENTRY : signs
    PROJECT ||--o{ EXPERIMENT : contains
    EXPERIMENT ||--o{ ENTRY : has
    EXPERIMENT |o--o{ LOT : uses
    LOT }o--o{ LOT : "derived from (lot_parents)"
    LOT ||--o{ LOT_EVENT : records
    LEDGER_BLOCK }o..|| ENTRY : "snapshots"
    LEDGER_BLOCK }o..|| LOT : "snapshots"

    USER { int id string username string role string password_hash }
    PROJECT { int id string code string title text description }
    EXPERIMENT { int id string title text objective string keywords string license }
    ENTRY { int id string kind string title text body_md text attachments_json int version string signature }
    LOT { int id string code string name string material float quantity string unit string origin }
    LOT_EVENT { int id string kind text note string actor }
    LEDGER_BLOCK { int index string timestamp string event string actor text payload_json string content_hash string prev_hash string block_hash }
```

## Quickstart

### Local (SQLite)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
flask --app lnl seed          # fictional demo data
flask --app lnl run --debug   # http://127.0.0.1:5000
```

Demo users (fictional): `alice`, `bob` (researchers) and `carol` (reviewer),
password `demo1234`.

### Docker Compose (PostgreSQL)

```bash
docker compose up --build -d
docker compose exec app python scripts/seed_demo.py
docker compose exec app flask --app lnl verify
# open http://localhost:8000
```

### Configuration

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `sqlite:///instance/lnl.db` | Any SQLAlchemy URL, e.g. `postgresql+psycopg://user:pw@host/db` |
| `LNL_SECRET_KEY` | `dev-change-me` | Session key and HMAC key for sign-off signatures. **Set it in production.** |

## API

All endpoints return JSON and require a session (`POST /api/auth/login`).

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/auth/login` | `{username, password}` - starts a session |
| `POST` | `/api/auth/logout` | Ends the session |
| `GET` | `/api/me` | Current user |
| `GET` / `POST` | `/api/projects` | List / create projects |
| `GET` / `POST` | `/api/projects/{id}/experiments` | List / create experiments |
| `GET` | `/api/experiments/{id}` | Experiment with entries and lots |
| `POST` | `/api/experiments/{id}/entries` | Create entry `{kind, title, body_md, attachments}` |
| `GET` / `PUT` | `/api/entries/{id}` | Read / update entry (author only, unsigned only) |
| `POST` | `/api/entries/{id}/sign` | Reviewer sign-off `{statement}` |
| `GET` | `/api/experiments/{id}/export.jsonld` | JSON-LD (schema.org + PROV-O) |
| `GET` | `/api/experiments/{id}/export.zip` | RO-Crate style package |
| `GET` / `POST` | `/api/lots` | List / create lots `{code, name, parents: [...]}` |
| `GET` | `/api/lots/{code}` | Lot with events |
| `POST` | `/api/lots/{code}/events` | Append a lot event `{kind, note}` |
| `GET` | `/api/lots/{code}/lineage` | Ancestors, descendants, nodes and edges |
| `GET` | `/api/ledger?offset=&limit=` | Raw ledger blocks |
| `GET` | `/api/ledger/verify` | Verification result (`200` intact, `409` tampered) |
| `GET` | `/api/ledger/merkle` | Daily Merkle roots |

```bash
curl -c jar -H 'Content-Type: application/json' \
     -d '{"username":"alice","password":"demo1234"}' localhost:5000/api/auth/login
curl -b jar localhost:5000/api/lots/PKG-031-N2/lineage
```

## Testing

```bash
pytest -q          # hash chain, tamper detection, lineage, FAIR export, API, CLI
ruff check . && ruff format --check .
```

The tamper tests edit the database behind the application's back (altered payloads,
re-hashed blocks, deleted blocks, edited actors, edited entries) and assert that
verification fails at the expected block.

## Roadmap

- [ ] Real file attachments with content-addressed storage
- [ ] Asymmetric (Ed25519) reviewer signatures with per-user keys
- [ ] Built-in RFC 3161 anchoring job (opt-in, off by default)
- [ ] Alembic migrations
- [ ] Interactive lineage graph in the UI
- [ ] Per-project permissions and audit export (CSV / PDF)

## License

[MIT](LICENSE) (c) 2025 Vincenzo Granata
