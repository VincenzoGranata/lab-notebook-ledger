"""FAIR metadata export: JSON-LD (schema.org + PROV-O) and an RO-Crate style zip."""

from __future__ import annotations

import io
import json
import zipfile

from . import ledger
from .models import Experiment, LedgerBlock, db
from .services import ancestors

CONTEXT = {
    "@vocab": "https://schema.org/",
    "prov": "http://www.w3.org/ns/prov#",
    "lnl": "https://w3id.org/lab-notebook-ledger/terms#",
}


def _person(user) -> dict:
    return {
        "@id": f"#person-{user.username}",
        "@type": "Person",
        "name": user.full_name,
        "identifier": user.username,
    }


def experiment_jsonld(exp: Experiment, base_url: str = "urn:lnl:") -> dict:
    """Describe an experiment as a schema.org Dataset with PROV-O lineage."""
    exp_id = f"{base_url}experiment/{exp.id}"
    people = {exp.owner.username: _person(exp.owner)}
    parts = []
    for entry in exp.entries:
        people.setdefault(entry.author.username, _person(entry.author))
        node = {
            "@id": f"{exp_id}/entry/{entry.id}",
            "@type": ["CreativeWork", "prov:Entity"],
            "name": entry.title,
            "additionalType": entry.kind,
            "text": entry.body_md,
            "encodingFormat": "text/markdown",
            "version": entry.version,
            "dateCreated": entry.created_at,
            "dateModified": entry.updated_at,
            "author": {"@id": f"#person-{entry.author.username}"},
            "prov:wasAttributedTo": {"@id": f"#person-{entry.author.username}"},
            "lnl:contentHash": "sha256:" + ledger.content_hash(entry.content()),
            "hasPart": [
                {
                    "@type": "MediaObject",
                    "name": a["name"],
                    "encodingFormat": a.get("media_type"),
                    "contentSize": a.get("size"),
                    "sha256": a.get("sha256"),
                }
                for a in entry.attachments
            ],
        }
        if entry.is_signed:
            people.setdefault(entry.signed_by.username, _person(entry.signed_by))
            node["lnl:approvedBy"] = {"@id": f"#person-{entry.signed_by.username}"}
            node["lnl:approvedAt"] = entry.signed_at
        parts.append(node)

    samples = []
    seen = set()
    for lot in exp.lots:
        for item in [lot, *ancestors(lot)]:
            if item.id in seen:
                continue
            seen.add(item.id)
            samples.append(
                {
                    "@id": f"{base_url}lot/{item.code}",
                    "@type": ["Thing", "prov:Entity"],
                    "identifier": item.code,
                    "name": item.name,
                    "material": item.material or None,
                    "lnl:quantity": item.quantity,
                    "lnl:unit": item.unit or None,
                    "lnl:origin": item.origin or None,
                    "prov:wasDerivedFrom": [
                        {"@id": f"{base_url}lot/{p.code}"} for p in item.parents
                    ],
                }
            )

    head = db.session.query(LedgerBlock).order_by(LedgerBlock.index.desc()).first()
    return {
        "@context": CONTEXT,
        "@id": exp_id,
        "@type": ["Dataset", "prov:Entity"],
        "name": exp.title,
        "description": exp.objective,
        "keywords": exp.keyword_list,
        "license": exp.license,
        "dateCreated": exp.created_at,
        "creator": {"@id": f"#person-{exp.owner.username}"},
        "isPartOf": {
            "@type": "ResearchProject",
            "identifier": exp.project.code,
            "name": exp.project.title,
        },
        "hasPart": parts,
        "lnl:samples": samples,
        "lnl:ledgerHead": head.block_hash if head else None,
        "@included": list(people.values()),
    }


def ro_crate_zip(exp: Experiment) -> bytes:
    """Build an RO-Crate-like package: metadata descriptor plus one file per entry."""
    doc = experiment_jsonld(exp, base_url="./")
    files = {}
    graph = [
        {
            "@id": "ro-crate-metadata.json",
            "@type": "CreativeWork",
            "conformsTo": {"@id": "https://w3id.org/ro/crate/1.1"},
            "about": {"@id": "./"},
        },
        {
            "@id": "./",
            "@type": "Dataset",
            "name": doc["name"],
            "description": doc["description"],
            "license": doc["license"],
            "keywords": doc["keywords"],
            "datePublished": doc["dateCreated"],
            "creator": doc["creator"],
            "hasPart": [],
        },
    ]
    for part in doc["hasPart"]:
        path = f"entries/{part['@id'].rsplit('/', 1)[-1]}-{part['additionalType']}.md"
        files[path] = f"# {part['name']}\n\n{part['text']}\n"
        graph[1]["hasPart"].append({"@id": path})
        file_node = {k: v for k, v in part.items() if k not in ("text", "@id")}
        file_node.update({"@id": path, "@type": "File"})
        graph.append(file_node)
    graph.extend(doc["lnl:samples"])
    graph.extend(doc["@included"])
    crate = {"@context": ["https://w3id.org/ro/crate/1.1/context", CONTEXT], "@graph": graph}

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ro-crate-metadata.json", json.dumps(crate, indent=2))
        zf.writestr("experiment.jsonld", json.dumps(doc, indent=2))
        for path, text in files.items():
            zf.writestr(path, text)
    return buf.getvalue()
