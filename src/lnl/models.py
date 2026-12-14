"""SQLAlchemy data model."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

ROLES = ("researcher", "reviewer")
ENTRY_KINDS = ("protocol", "observation", "result")


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(200), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default="researcher")
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "role": self.role,
        }


class Project(db.Model):
    __tablename__ = "projects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.String(40), nullable=False, default=utcnow_iso)
    experiments = db.relationship("Experiment", back_populates="project", order_by="Experiment.id")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "code": self.code,
            "title": self.title,
            "description": self.description,
            "created_at": self.created_at,
            "experiment_count": len(self.experiments),
        }


class Experiment(db.Model):
    __tablename__ = "experiments"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    objective = db.Column(db.Text, nullable=False, default="")
    keywords = db.Column(db.String(400), nullable=False, default="")
    license = db.Column(
        db.String(200), nullable=False, default="https://creativecommons.org/licenses/by/4.0/"
    )
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.String(40), nullable=False, default=utcnow_iso)

    project = db.relationship("Project", back_populates="experiments")
    owner = db.relationship("User")
    entries = db.relationship("Entry", back_populates="experiment", order_by="Entry.id")
    lots = db.relationship("Lot", back_populates="experiment", order_by="Lot.id")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "title": self.title,
            "objective": self.objective,
            "keywords": self.keyword_list,
            "license": self.license,
            "owner": self.owner.username,
            "created_at": self.created_at,
        }

    @property
    def keyword_list(self) -> list[str]:
        return [k.strip() for k in self.keywords.split(",") if k.strip()]


class Entry(db.Model):
    __tablename__ = "entries"

    id = db.Column(db.Integer, primary_key=True)
    experiment_id = db.Column(db.Integer, db.ForeignKey("experiments.id"), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    body_md = db.Column(db.Text, nullable=False, default="")
    attachments_json = db.Column(db.Text, nullable=False, default="[]")
    version = db.Column(db.Integer, nullable=False, default=1)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.String(40), nullable=False, default=utcnow_iso)
    updated_at = db.Column(db.String(40), nullable=False, default=utcnow_iso)
    signed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    signed_at = db.Column(db.String(40))
    signature = db.Column(db.String(128))

    experiment = db.relationship("Experiment", back_populates="entries")
    author = db.relationship("User", foreign_keys=[author_id])
    signed_by = db.relationship("User", foreign_keys=[signed_by_id])

    @property
    def attachments(self) -> list[dict]:
        return json.loads(self.attachments_json or "[]")

    @attachments.setter
    def attachments(self, value: list[dict]) -> None:
        self.attachments_json = json.dumps(value or [])

    @property
    def is_signed(self) -> bool:
        return self.signed_by_id is not None

    def content(self) -> dict:
        """The canonical content that gets hashed into the ledger."""
        return {
            "entry_id": self.id,
            "experiment_id": self.experiment_id,
            "kind": self.kind,
            "title": self.title,
            "body_md": self.body_md,
            "attachments": self.attachments,
            "version": self.version,
            "author": self.author.username,
        }

    def to_dict(self) -> dict:
        data = self.content()
        data.update(
            id=self.id,
            created_at=self.created_at,
            updated_at=self.updated_at,
            signed_by=self.signed_by.username if self.signed_by else None,
            signed_at=self.signed_at,
            signature=self.signature,
        )
        return data


lot_parents = db.Table(
    "lot_parents",
    db.Column("parent_id", db.Integer, db.ForeignKey("lots.id"), primary_key=True),
    db.Column("child_id", db.Integer, db.ForeignKey("lots.id"), primary_key=True),
)


class Lot(db.Model):
    """A sample or material lot. Lots derive from zero or more parent lots."""

    __tablename__ = "lots"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(80), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    material = db.Column(db.String(200), nullable=False, default="")
    quantity = db.Column(db.Float)
    unit = db.Column(db.String(20), nullable=False, default="")
    origin = db.Column(db.String(200), nullable=False, default="")
    experiment_id = db.Column(db.Integer, db.ForeignKey("experiments.id"))
    created_at = db.Column(db.String(40), nullable=False, default=utcnow_iso)

    experiment = db.relationship("Experiment", back_populates="lots")
    parents = db.relationship(
        "Lot",
        secondary=lot_parents,
        primaryjoin=id == lot_parents.c.child_id,
        secondaryjoin=id == lot_parents.c.parent_id,
        backref="children",
        order_by="Lot.id",
    )
    events = db.relationship("LotEvent", back_populates="lot", order_by="LotEvent.id")

    def content(self) -> dict:
        return {
            "lot_id": self.id,
            "code": self.code,
            "name": self.name,
            "material": self.material,
            "quantity": None if self.quantity is None else float(self.quantity),
            "unit": self.unit,
            "origin": self.origin,
            "experiment_id": self.experiment_id,
            "parents": sorted(p.code for p in self.parents),
        }

    def to_dict(self) -> dict:
        data = self.content()
        data.update(
            id=self.id, created_at=self.created_at, children=sorted(c.code for c in self.children)
        )
        return data


class LotEvent(db.Model):
    __tablename__ = "lot_events"

    id = db.Column(db.Integer, primary_key=True)
    lot_id = db.Column(db.Integer, db.ForeignKey("lots.id"), nullable=False)
    kind = db.Column(db.String(40), nullable=False)
    note = db.Column(db.Text, nullable=False, default="")
    actor = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.String(40), nullable=False, default=utcnow_iso)

    lot = db.relationship("Lot", back_populates="events")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "lot": self.lot.code,
            "kind": self.kind,
            "note": self.note,
            "actor": self.actor,
            "created_at": self.created_at,
        }


class LedgerBlock(db.Model):
    """One append-only block of the hash chain."""

    __tablename__ = "ledger_blocks"

    index = db.Column(db.Integer, primary_key=True, autoincrement=False)
    timestamp = db.Column(db.String(40), nullable=False)
    event = db.Column(db.String(40), nullable=False)
    subject_type = db.Column(db.String(20), nullable=False)
    subject_id = db.Column(db.Integer, nullable=False)
    actor = db.Column(db.String(80), nullable=False)
    payload_json = db.Column(db.Text, nullable=False)
    content_hash = db.Column(db.String(64), nullable=False)
    prev_hash = db.Column(db.String(64), nullable=False)
    block_hash = db.Column(db.String(64), nullable=False, unique=True)

    @property
    def payload(self) -> dict:
        return json.loads(self.payload_json)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "event": self.event,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "actor": self.actor,
            "payload": self.payload,
            "content_hash": self.content_hash,
            "prev_hash": self.prev_hash,
            "block_hash": self.block_hash,
        }
