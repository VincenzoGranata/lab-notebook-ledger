"""Domain operations. Every state change that matters is written to the ledger
in the same transaction as the record itself."""

from __future__ import annotations

from collections import deque

from flask import current_app

from . import ledger
from .models import ENTRY_KINDS, Entry, Experiment, Lot, LotEvent, Project, User, db, utcnow_iso


class DomainError(ValueError):
    """Raised for invalid operations; mapped to HTTP 400/403/409 by the API."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def create_user(
    username: str, password: str, role: str = "researcher", full_name: str = ""
) -> User:
    if role not in ("researcher", "reviewer"):
        raise DomainError(f"unknown role {role!r}")
    user = User(username=username, role=role, full_name=full_name or username)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def create_project(code: str, title: str, description: str = "") -> Project:
    project = Project(code=code, title=title, description=description)
    db.session.add(project)
    db.session.commit()
    return project


def create_experiment(
    project: Project, owner: User, title: str, objective: str = "", keywords: str = ""
) -> Experiment:
    exp = Experiment(
        project=project, owner=owner, title=title, objective=objective, keywords=keywords
    )
    db.session.add(exp)
    db.session.commit()
    return exp


def create_entry(
    experiment: Experiment,
    author: User,
    kind: str,
    title: str,
    body_md: str = "",
    attachments: list[dict] | None = None,
) -> Entry:
    if kind not in ENTRY_KINDS:
        raise DomainError(f"kind must be one of {', '.join(ENTRY_KINDS)}")
    if not title.strip():
        raise DomainError("title is required")
    entry = Entry(
        experiment=experiment, author=author, kind=kind, title=title.strip(), body_md=body_md
    )
    entry.attachments = _clean_attachments(attachments)
    db.session.add(entry)
    db.session.flush()
    ledger.append("entry.created", "entry", entry.id, author.username, entry.content())
    db.session.commit()
    return entry


def update_entry(entry: Entry, actor: User, **changes) -> Entry:
    if entry.is_signed:
        raise DomainError("entry is signed and can no longer be edited", 409)
    if actor.id != entry.author_id:
        raise DomainError("only the author can edit an entry", 403)
    if changes.get("kind") is not None and changes["kind"] not in ENTRY_KINDS:
        raise DomainError(f"kind must be one of {', '.join(ENTRY_KINDS)}")
    for key in ("kind", "title", "body_md"):
        if changes.get(key) is not None:
            setattr(entry, key, changes[key])
    if changes.get("attachments") is not None:
        entry.attachments = _clean_attachments(changes["attachments"])
    entry.version += 1
    entry.updated_at = utcnow_iso()
    ledger.append("entry.updated", "entry", entry.id, actor.username, entry.content())
    db.session.commit()
    return entry


def sign_entry(entry: Entry, reviewer: User, statement: str = "Reviewed and approved") -> Entry:
    if reviewer.role != "reviewer":
        raise DomainError("only reviewers can sign entries", 403)
    if reviewer.id == entry.author_id:
        raise DomainError("authors cannot sign their own entries", 403)
    if entry.is_signed:
        raise DomainError("entry is already signed", 409)
    digest = ledger.content_hash(entry.content())
    signed_at = utcnow_iso()
    signature = ledger.sign(
        current_app.config["SECRET_KEY"], f"{digest}|{reviewer.username}|{signed_at}"
    )
    entry.signed_by = reviewer
    entry.signed_at = signed_at
    entry.signature = signature
    ledger.append(
        "entry.signed",
        "entry",
        entry.id,
        reviewer.username,
        {
            "entry_id": entry.id,
            "version": entry.version,
            "content_hash": digest,
            "reviewer": reviewer.username,
            "signed_at": signed_at,
            "statement": statement,
            "signature": signature,
        },
    )
    db.session.commit()
    return entry


def _clean_attachments(items: list[dict] | None) -> list[dict]:
    """Attachments are metadata only (name, media type, size, checksum)."""
    cleaned = []
    for item in items or []:
        if not item.get("name"):
            raise DomainError("attachment name is required")
        cleaned.append(
            {
                k: item.get(k)
                for k in ("name", "media_type", "size", "sha256")
                if item.get(k) is not None
            }
        )
    return cleaned


# --- lots and lineage ----------------------------------------------------------------


def create_lot(
    actor: User,
    code: str,
    name: str,
    *,
    material: str = "",
    quantity: float | None = None,
    unit: str = "",
    origin: str = "",
    experiment: Experiment | None = None,
    parent_codes: list[str] | None = None,
) -> Lot:
    if db.session.query(Lot).filter_by(code=code).first():
        raise DomainError(f"lot {code} already exists", 409)
    parents = []
    for pc in parent_codes or []:
        parent = db.session.query(Lot).filter_by(code=pc).first()
        if parent is None:
            raise DomainError(f"unknown parent lot {pc}")
        parents.append(parent)
    lot = Lot(
        code=code,
        name=name,
        material=material,
        quantity=quantity,
        unit=unit,
        origin=origin,
        experiment=experiment,
        parents=parents,
    )
    db.session.add(lot)
    db.session.flush()
    ledger.append("lot.created", "lot", lot.id, actor.username, lot.content())
    db.session.commit()
    return lot


def add_lot_event(lot: Lot, actor: User, kind: str, note: str = "") -> LotEvent:
    event = LotEvent(lot=lot, kind=kind, note=note, actor=actor.username)
    db.session.add(event)
    db.session.flush()
    ledger.append(
        "lot.event",
        "lot",
        lot.id,
        actor.username,
        {
            "lot": lot.code,
            "event_id": event.id,
            "kind": kind,
            "note": note,
            "at": event.created_at,
        },
    )
    db.session.commit()
    return event


def ancestors(lot: Lot) -> list[Lot]:
    """All upstream lots (breadth-first, nearest first, no duplicates)."""
    return _walk(lot, lambda x: x.parents)


def descendants(lot: Lot) -> list[Lot]:
    """All downstream lots (breadth-first)."""
    return _walk(lot, lambda x: x.children)


def _walk(start: Lot, step) -> list[Lot]:
    seen = {start.id}
    order: list[Lot] = []
    queue = deque(step(start))
    while queue:
        node = queue.popleft()
        if node.id in seen:
            continue
        seen.add(node.id)
        order.append(node)
        queue.extend(step(node))
    return order


def lineage_graph(lot: Lot) -> dict:
    """Nodes and parent->child edges for the full connected lineage of a lot."""
    nodes = {lot.id: lot}
    for other in ancestors(lot) + descendants(lot):
        nodes[other.id] = other
    edges = sorted({(p.code, n.code) for n in nodes.values() for p in n.parents if p.id in nodes})
    return {
        "root": lot.code,
        "nodes": [nodes[i].to_dict() for i in sorted(nodes)],
        "edges": [{"from": a, "to": b} for a, b in edges],
    }


def lineage_mermaid(lot: Lot) -> str:
    graph = lineage_graph(lot)
    lines = ["graph LR"]
    for node in graph["nodes"]:
        ident = _mid(node["code"])
        lines.append(f'  {ident}["{node["code"]}<br/>{node["name"]}"]')
    for edge in graph["edges"]:
        lines.append(f"  {_mid(edge['from'])} --> {_mid(edge['to'])}")
    lines.append(f"  style {_mid(lot.code)} stroke-width:3px")
    return "\n".join(lines)


def _mid(code: str) -> str:
    return "n_" + "".join(c if c.isalnum() else "_" for c in code)
