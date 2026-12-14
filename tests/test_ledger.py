from sqlalchemy import text

from lnl import ledger
from lnl.models import Entry, LedgerBlock, db


def test_canonical_json_is_order_independent():
    assert ledger.canonical_json({"b": 1, "a": [2, 1]}) == ledger.canonical_json(
        {"a": [2, 1], "b": 1}
    )
    assert ledger.canonical_json({"x": "caffè"}) == '{"x":"caffè"}'


def test_empty_chain_verifies(app):
    result = ledger.verify_chain()
    assert result.ok and result.blocks_checked == 0 and result.head_hash is None


def test_chain_links_and_genesis(seeded):
    blocks = db.session.query(LedgerBlock).order_by(LedgerBlock.index).all()
    assert len(blocks) > 10
    assert blocks[0].prev_hash == ledger.GENESIS_PREV
    for prev, cur in zip(blocks, blocks[1:], strict=False):
        assert cur.prev_hash == prev.block_hash
        assert cur.index == prev.index + 1
        assert cur.content_hash == ledger.content_hash(cur.payload)
    result = ledger.verify_chain()
    assert result.ok, result
    assert result.head_hash == blocks[-1].block_hash


def _tamper(sql, **params):
    db.session.execute(text(sql), params)
    db.session.commit()
    db.session.expire_all()


def test_detects_altered_payload(seeded):
    _tamper(
        "UPDATE ledger_blocks SET payload_json = replace(payload_json, 'Air', 'Vacuum') "
        "WHERE event = 'entry.created' AND payload_json LIKE '%Lycopene retention%'"
    )
    result = ledger.verify_chain()
    target = db.session.query(LedgerBlock).filter(LedgerBlock.payload_json.like("%Vacuum%")).one()
    assert not result.ok
    assert result.broken_index == target.index
    assert "payload" in result.reason


def test_detects_payload_rewritten_with_matching_content_hash(seeded):
    block = db.session.get(LedgerBlock, 3)
    forged = block.payload
    forged["name"] = "forged"
    _tamper(
        'UPDATE ledger_blocks SET payload_json = :p, content_hash = :h WHERE "index" = 3',
        p=ledger.canonical_json(forged),
        h=ledger.content_hash(forged),
    )
    result = ledger.verify_chain()
    assert not result.ok and result.broken_index == 3
    assert "header" in result.reason


def test_detects_rehashed_block_by_broken_link(seeded):
    """Even a fully recomputed block breaks the link to its successor."""
    block = db.session.get(LedgerBlock, 2)
    forged = block.payload
    forged["quantity"] = 999
    block.payload_json = ledger.canonical_json(forged)
    block.content_hash = ledger.content_hash(forged)
    block.block_hash = ledger.compute_block_hash(block)
    db.session.commit()
    result = ledger.verify_chain(check_records=False)
    assert not result.ok and result.broken_index == 3
    assert "prev_hash" in result.reason


def test_detects_deleted_block(seeded):
    _tamper('DELETE FROM ledger_blocks WHERE "index" = 5')
    result = ledger.verify_chain()
    assert not result.ok and result.broken_index == 6
    assert "missing" in result.reason


def test_detects_record_edited_outside_ledger(seeded):
    entry = db.session.query(Entry).filter_by(title="Day 7 visual inspection").one()
    _tamper("UPDATE entries SET body_md = 'nothing to see' WHERE id = :i", i=entry.id)
    result = ledger.verify_chain()
    assert not result.ok
    assert result.broken_index is None
    assert {
        "subject": f"entry:{entry.id}",
        "ledger_index": result.drift[0]["ledger_index"],
    } in result.drift


def test_merkle_root_properties():
    a, b, c = (ledger.sha256_hex(x) for x in "abc")
    assert ledger.merkle_root([]) is None
    assert ledger.merkle_root([a]) == a
    assert ledger.merkle_root([a, b, c]) == ledger.merkle_root([a, b, c, c])
    assert ledger.merkle_root([a, b]) != ledger.merkle_root([b, a])


def test_daily_merkle_roots_cover_all_blocks(seeded):
    roots = ledger.daily_merkle_roots()
    assert sum(r["blocks"] for r in roots) == db.session.query(LedgerBlock).count()
    assert all(len(r["merkle_root"]) == 64 for r in roots)
