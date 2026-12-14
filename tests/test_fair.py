import io
import json
import zipfile

from lnl import fair, ledger
from lnl.models import Experiment, db


def _exp1():
    return db.session.query(Experiment).order_by(Experiment.id).first()


def test_jsonld_structure(seeded):
    doc = fair.experiment_jsonld(_exp1())
    assert doc["@context"]["@vocab"] == "https://schema.org/"
    assert "prov" in doc["@context"]
    assert "Dataset" in doc["@type"]
    assert doc["license"].startswith("https://creativecommons.org/")
    assert "lycopene" in doc["keywords"]
    kinds = {p["additionalType"] for p in doc["hasPart"]}
    assert kinds == {"protocol", "observation", "result"}
    signed = [p for p in doc["hasPart"] if "lnl:approvedBy" in p]
    assert len(signed) == 2
    assert doc["lnl:ledgerHead"] == ledger.last_block().block_hash
    json.dumps(doc)  # serialisable


def test_jsonld_prov_lineage(seeded):
    doc = fair.experiment_jsonld(_exp1(), base_url="urn:test:")
    samples = {s["identifier"]: s for s in doc["lnl:samples"]}
    assert "RAW-TOM-0412" in samples  # upstream lots are included
    derived = {d["@id"] for d in samples["PUR-2025-031"]["prov:wasDerivedFrom"]}
    assert derived == {
        "urn:test:lot/RAW-TOM-0412",
        "urn:test:lot/RAW-TOM-0413",
        "urn:test:lot/ING-SALT-77",
    }


def test_content_hash_matches_entry(seeded):
    exp = _exp1()
    doc = fair.experiment_jsonld(exp)
    first = doc["hasPart"][0]
    assert first["lnl:contentHash"] == "sha256:" + ledger.content_hash(exp.entries[0].content())


def test_ro_crate_zip(seeded):
    data = fair.ro_crate_zip(_exp1())
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        assert "ro-crate-metadata.json" in names
        assert "experiment.jsonld" in names
        assert sum(n.startswith("entries/") for n in names) == 3
        crate = json.loads(zf.read("ro-crate-metadata.json"))
    ids = {n["@id"] for n in crate["@graph"]}
    assert {"ro-crate-metadata.json", "./"} <= ids
    root = next(n for n in crate["@graph"] if n["@id"] == "./")
    assert len(root["hasPart"]) == 3
