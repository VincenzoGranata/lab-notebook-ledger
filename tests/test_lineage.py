import pytest

from lnl import services
from lnl.models import Lot, User, db


def _lot(code):
    return db.session.query(Lot).filter_by(code=code).one()


def test_ancestors_traverse_multiple_levels(seeded):
    codes = [x.code for x in services.ancestors(_lot("PAS-031-70"))]
    assert codes[:2] == ["PKG-031-AIR", "PUR-2025-031"]
    assert set(codes) == {
        "PKG-031-AIR",
        "PUR-2025-031",
        "RAW-TOM-0412",
        "RAW-TOM-0413",
        "ING-SALT-77",
    }


def test_descendants_of_raw_material(seeded):
    codes = {x.code for x in services.descendants(_lot("RAW-TOM-0412"))}
    assert codes == {"PUR-2025-031", "PKG-031-AIR", "PKG-031-N2", "PAS-031-70"}


def test_diamond_lineage_has_no_duplicates(seeded):
    user = db.session.query(User).filter_by(username="alice").one()
    services.create_lot(user, "MIX-1", "Blend", parent_codes=["PKG-031-AIR", "PKG-031-N2"])
    codes = [x.code for x in services.ancestors(_lot("MIX-1"))]
    assert len(codes) == len(set(codes))
    assert codes.count("PUR-2025-031") == 1


def test_lineage_graph_edges(seeded):
    graph = services.lineage_graph(_lot("PUR-2025-031"))
    assert {"from": "RAW-TOM-0412", "to": "PUR-2025-031"} in graph["edges"]
    assert {"from": "PKG-031-AIR", "to": "PAS-031-70"} in graph["edges"]
    assert "graph LR" in services.lineage_mermaid(_lot("PUR-2025-031"))


def test_unknown_parent_rejected(seeded):
    user = db.session.query(User).filter_by(username="alice").one()
    with pytest.raises(services.DomainError):
        services.create_lot(user, "BAD-1", "Bad", parent_codes=["NOPE"])
