"""REST JSON API."""

from __future__ import annotations

from flask import Blueprint, Response, abort, g, jsonify, request

from . import fair, ledger, services
from .auth import login_required, role_required
from .models import Entry, Experiment, LedgerBlock, Lot, Project, db
from .services import DomainError

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.errorhandler(DomainError)
def domain_error(err: DomainError):
    return jsonify(error=str(err)), err.status


def _get_or_404(model, ident):
    obj = db.session.get(model, ident)
    if obj is None:
        abort(404)
    return obj


def _lot_or_404(code: str) -> Lot:
    lot = db.session.query(Lot).filter_by(code=code).first()
    if lot is None:
        abort(404)
    return lot


def _json() -> dict:
    return request.get_json(silent=True) or {}


@bp.get("/me")
@login_required
def me():
    return jsonify(g.user.to_dict())


@bp.get("/projects")
@login_required
def list_projects():
    return jsonify([p.to_dict() for p in db.session.query(Project).order_by(Project.id)])


@bp.post("/projects")
@login_required
def create_project():
    data = _json()
    if not data.get("code") or not data.get("title"):
        raise DomainError("code and title are required")
    project = services.create_project(data["code"], data["title"], data.get("description", ""))
    return jsonify(project.to_dict()), 201


@bp.get("/projects/<int:pid>/experiments")
@login_required
def list_experiments(pid: int):
    return jsonify([e.to_dict() for e in _get_or_404(Project, pid).experiments])


@bp.post("/projects/<int:pid>/experiments")
@login_required
def create_experiment(pid: int):
    data = _json()
    if not data.get("title"):
        raise DomainError("title is required")
    exp = services.create_experiment(_get_or_404(Project, pid), g.user, data["title"],
                                     data.get("objective", ""), data.get("keywords", ""))
    return jsonify(exp.to_dict()), 201


@bp.get("/experiments/<int:eid>")
@login_required
def get_experiment(eid: int):
    exp = _get_or_404(Experiment, eid)
    data = exp.to_dict()
    data["entries"] = [e.to_dict() for e in exp.entries]
    data["lots"] = [lot.code for lot in exp.lots]
    return jsonify(data)


@bp.post("/experiments/<int:eid>/entries")
@login_required
def create_entry(eid: int):
    data = _json()
    entry = services.create_entry(_get_or_404(Experiment, eid), g.user, data.get("kind", ""),
                                  data.get("title", ""), data.get("body_md", ""),
                                  data.get("attachments"))
    return jsonify(entry.to_dict()), 201


@bp.get("/entries/<int:entry_id>")
@login_required
def get_entry(entry_id: int):
    return jsonify(_get_or_404(Entry, entry_id).to_dict())


@bp.put("/entries/<int:entry_id>")
@login_required
def update_entry(entry_id: int):
    data = _json()
    entry = services.update_entry(_get_or_404(Entry, entry_id), g.user,
                                  **{k: data.get(k) for k in
                                     ("kind", "title", "body_md", "attachments")})
    return jsonify(entry.to_dict())


@bp.post("/entries/<int:entry_id>/sign")
@role_required("reviewer")
def sign_entry(entry_id: int):
    statement = _json().get("statement", "Reviewed and approved")
    entry = services.sign_entry(_get_or_404(Entry, entry_id), g.user, statement)
    return jsonify(entry.to_dict())


@bp.get("/experiments/<int:eid>/export.jsonld")
@login_required
def export_jsonld(eid: int):
    doc = fair.experiment_jsonld(_get_or_404(Experiment, eid), base_url=request.host_url)
    return Response(ledger.canonical_json(doc), mimetype="application/ld+json")


@bp.get("/experiments/<int:eid>/export.zip")
@login_required
def export_zip(eid: int):
    payload = fair.ro_crate_zip(_get_or_404(Experiment, eid))
    return Response(payload, mimetype="application/zip", headers={
        "Content-Disposition": f'attachment; filename="experiment-{eid}-ro-crate.zip"'})


@bp.get("/lots")
@login_required
def list_lots():
    return jsonify([lot.to_dict() for lot in db.session.query(Lot).order_by(Lot.id)])


@bp.post("/lots")
@login_required
def create_lot():
    data = _json()
    if not data.get("code") or not data.get("name"):
        raise DomainError("code and name are required")
    exp = _get_or_404(Experiment, data["experiment_id"]) if data.get("experiment_id") else None
    lot = services.create_lot(g.user, data["code"], data["name"],
                              material=data.get("material", ""),
                              quantity=data.get("quantity"), unit=data.get("unit", ""),
                              origin=data.get("origin", ""), experiment=exp,
                              parent_codes=data.get("parents", []))
    return jsonify(lot.to_dict()), 201


@bp.get("/lots/<code>")
@login_required
def get_lot(code: str):
    lot = _lot_or_404(code)
    data = lot.to_dict()
    data["events"] = [e.to_dict() for e in lot.events]
    return jsonify(data)


@bp.post("/lots/<code>/events")
@login_required
def add_lot_event(code: str):
    data = _json()
    if not data.get("kind"):
        raise DomainError("kind is required")
    event = services.add_lot_event(_lot_or_404(code), g.user, data["kind"], data.get("note", ""))
    return jsonify(event.to_dict()), 201


@bp.get("/lots/<code>/lineage")
@login_required
def lot_lineage(code: str):
    lot = _lot_or_404(code)
    graph = services.lineage_graph(lot)
    graph["ancestors"] = [x.code for x in services.ancestors(lot)]
    graph["descendants"] = [x.code for x in services.descendants(lot)]
    return jsonify(graph)


@bp.get("/ledger")
@login_required
def list_ledger():
    limit = min(request.args.get("limit", 100, type=int), 1000)
    offset = request.args.get("offset", 0, type=int)
    blocks = (db.session.query(LedgerBlock).order_by(LedgerBlock.index)
              .offset(offset).limit(limit))
    return jsonify([b.to_dict() for b in blocks])


@bp.get("/ledger/verify")
@login_required
def verify():
    result = ledger.verify_chain()
    return jsonify(result.to_dict()), (200 if result.ok else 409)


@bp.get("/ledger/merkle")
@login_required
def merkle():
    return jsonify(ledger.daily_merkle_roots())
