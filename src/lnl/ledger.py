"""Append-only, hash-chained ledger.

Each block commits to:

* ``content_hash`` - SHA-256 of the canonical JSON of the event payload
* ``prev_hash``    - the ``block_hash`` of the previous block (zeros for genesis)
* ``block_hash``   - SHA-256 of the canonical JSON of the block header
  (index, timestamp, event, subject, actor, content_hash, prev_hash)

Changing any stored byte of a block, deleting a block or reordering blocks
breaks at least one of those links, and :func:`verify_chain` reports the first
block where the chain stops being consistent.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass, field

from .models import Entry, LedgerBlock, Lot, db, utcnow_iso

GENESIS_PREV = "0" * 64


def canonical_json(data) -> str:
    """Deterministic JSON: sorted keys, no insignificant whitespace, UTF-8."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(payload: dict) -> str:
    return sha256_hex(canonical_json(payload))


def header_of(block: LedgerBlock) -> dict:
    return {
        "index": block.index,
        "timestamp": block.timestamp,
        "event": block.event,
        "subject_type": block.subject_type,
        "subject_id": block.subject_id,
        "actor": block.actor,
        "content_hash": block.content_hash,
        "prev_hash": block.prev_hash,
    }


def compute_block_hash(block: LedgerBlock) -> str:
    return sha256_hex(canonical_json(header_of(block)))


def last_block() -> LedgerBlock | None:
    return db.session.query(LedgerBlock).order_by(LedgerBlock.index.desc()).first()


def append(
    event: str, subject_type: str, subject_id: int, actor: str, payload: dict
) -> LedgerBlock:
    """Append a block to the chain. The caller is responsible for committing."""
    prev = last_block()
    block = LedgerBlock(
        index=(prev.index + 1) if prev else 0,
        timestamp=utcnow_iso(),
        event=event,
        subject_type=subject_type,
        subject_id=subject_id,
        actor=actor,
        payload_json=canonical_json(payload),
        content_hash=content_hash(payload),
        prev_hash=prev.block_hash if prev else GENESIS_PREV,
    )
    block.block_hash = compute_block_hash(block)
    db.session.add(block)
    db.session.flush()
    return block


@dataclass
class VerificationResult:
    ok: bool
    blocks_checked: int
    head_hash: str | None
    broken_index: int | None = None
    reason: str | None = None
    drift: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def verify_chain(check_records: bool = True) -> VerificationResult:
    """Walk the chain from genesis and recompute every hash.

    With ``check_records`` the live entries and lots are also compared with
    the latest ledger snapshot, which catches edits made directly in the
    database that bypass the ledger altogether ("drift").
    """
    blocks = db.session.query(LedgerBlock).order_by(LedgerBlock.index).all()
    expected_prev = GENESIS_PREV
    for position, block in enumerate(blocks):
        fail = None
        if block.index != position:
            fail = f"expected block index {position}, found {block.index} (missing block?)"
        elif block.prev_hash != expected_prev:
            fail = "prev_hash does not match the hash of the previous block"
        elif content_hash(json.loads(block.payload_json)) != block.content_hash:
            fail = "payload does not match content_hash (payload altered)"
        elif compute_block_hash(block) != block.block_hash:
            fail = "block header does not match block_hash (header altered)"
        if fail:
            return VerificationResult(False, position, None, block.index, fail)
        expected_prev = block.block_hash

    head = blocks[-1].block_hash if blocks else None
    result = VerificationResult(True, len(blocks), head)
    if check_records:
        result.drift = record_drift()
        if result.drift:
            result.ok = False
            result.reason = "live records differ from their last ledger snapshot"
    return result


def latest_snapshot(subject_type: str, subject_id: int) -> LedgerBlock | None:
    return (
        db.session.query(LedgerBlock)
        .filter_by(subject_type=subject_type, subject_id=subject_id)
        .filter(LedgerBlock.event.in_(SNAPSHOT_EVENTS))
        .order_by(LedgerBlock.index.desc())
        .first()
    )


SNAPSHOT_EVENTS = ("entry.created", "entry.updated", "lot.created")


def record_drift() -> list[dict]:
    drift = []
    for entry in db.session.query(Entry).order_by(Entry.id):
        snap = latest_snapshot("entry", entry.id)
        if snap is None or snap.content_hash != content_hash(entry.content()):
            drift.append(
                {"subject": f"entry:{entry.id}", "ledger_index": snap.index if snap else None}
            )
    for lot in db.session.query(Lot).order_by(Lot.id):
        snap = latest_snapshot("lot", lot.id)
        if snap is None or snap.content_hash != content_hash(lot.content()):
            drift.append(
                {"subject": f"lot:{lot.code}", "ledger_index": snap.index if snap else None}
            )
    return drift


def sign(secret: str, message: str) -> str:
    """HMAC-SHA256 signature used for reviewer sign-off."""
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


# --- Merkle roots --------------------------------------------------------------------


def merkle_root(leaves: list[str]) -> str | None:
    """Bitcoin-style Merkle root over hex digests (odd node is duplicated)."""
    if not leaves:
        return None
    level = [bytes.fromhex(h) for h in leaves]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [hashlib.sha256(level[i] + level[i + 1]).digest() for i in range(0, len(level), 2)]
    return level[0].hex()


def daily_merkle_roots() -> list[dict]:
    """One Merkle root per UTC day over that day's block hashes."""
    days: dict[str, list[LedgerBlock]] = {}
    for block in db.session.query(LedgerBlock).order_by(LedgerBlock.index):
        days.setdefault(block.timestamp[:10], []).append(block)
    return [
        {
            "date": day,
            "blocks": len(bs),
            "first_index": bs[0].index,
            "last_index": bs[-1].index,
            "merkle_root": merkle_root([b.block_hash for b in bs]),
        }
        for day, bs in sorted(days.items())
    ]
