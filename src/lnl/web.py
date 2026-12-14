"""Server-rendered web UI."""

from __future__ import annotations

import json

import markdown as md
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from markupsafe import Markup

from . import ledger, services
from .auth import login_required, role_required
from .models import ENTRY_KINDS, Entry, Experiment, LedgerBlock, Lot, Project, db
from .services import DomainError

bp = Blueprint("web", __name__)


@bp.app_template_filter("markdown")
def render_markdown(text: str) -> Markup:
    # Raw HTML in entries is escaped; only Markdown syntax is rendered.
    html = md.markdown(text or "", extensions=["tables", "fenced_code"])
    return Markup(html.replace("&amp;lt;", "&lt;"))


@bp.app_template_filter("short")
def short_hash(value: str | None, n: int = 12) -> str:
    return (value or "")[:n]


def _get(model, ident):
    obj = db.session.get(model, ident)
    if obj is None:
        abort(404)
    return obj


@bp.route("/")
@login_required
def index():
    projects = db.session.query(Project).order_by(Project.id).all()
    head = ledger.last_block()
    return render_template("projects.html", projects=projects, head=head)


@bp.route("/projects/new", methods=["GET", "POST"])
@login_required
def new_project():
    if request.method == "POST":
        project = services.create_project(request.form["code"], request.form["title"],
                                          request.form.get("description", ""))
        return redirect(url_for("web.project", pid=project.id))
    return render_template("project_form.html")


@bp.route("/projects/<int:pid>", methods=["GET", "POST"])
@login_required
def project(pid: int):
    proj = _get(Project, pid)
    if request.method == "POST":
        exp = services.create_experiment(proj, g.user, request.form["title"],
                                         request.form.get("objective", ""),
                                         request.form.get("keywords", ""))
        return redirect(url_for("web.experiment", eid=exp.id))
    return render_template("project.html", project=proj)


@bp.route("/experiments/<int:eid>")
@login_required
def experiment(eid: int):
    return render_template("experiment.html", exp=_get(Experiment, eid))


@bp.route("/experiments/<int:eid>/entries/new", methods=["GET", "POST"])
@bp.route("/entries/<int:entry_id>/edit", methods=["GET", "POST"])
@login_required
def entry_editor(eid: int | None = None, entry_id: int | None = None):
    entry = _get(Entry, entry_id) if entry_id else None
    exp = entry.experiment if entry else _get(Experiment, eid)
    if request.method == "POST":
        try:
            attachments = json.loads(request.form.get("attachments") or "[]")
        except json.JSONDecodeError:
            attachments = None
        try:
            if attachments is None:
                raise DomainError("attachments must be a JSON list")
            fields = {"kind": request.form["kind"], "title": request.form["title"],
                      "body_md": request.form.get("body_md", ""), "attachments": attachments}
            if entry:
                services.update_entry(entry, g.user, **fields)
            else:
                entry = services.create_entry(exp, g.user, **fields)
            flash(f"Entry saved and recorded in ledger (v{entry.version}).", "ok")
            return redirect(url_for("web.entry", entry_id=entry.id))
        except DomainError as err:
            flash(str(err), "error")
    return render_template("entry_form.html", exp=exp, entry=entry, kinds=ENTRY_KINDS)


@bp.route("/entries/<int:entry_id>")
@login_required
def entry(entry_id: int):
    item = _get(Entry, entry_id)
    blocks = (db.session.query(LedgerBlock).filter_by(subject_type="entry", subject_id=item.id)
              .order_by(LedgerBlock.index).all())
    return render_template("entry.html", entry=item, blocks=blocks,
                           current_hash=ledger.content_hash(item.content()))


@bp.post("/entries/<int:entry_id>/sign")
@role_required("reviewer")
def sign_entry(entry_id: int):
    try:
        services.sign_entry(_get(Entry, entry_id), g.user,
                            request.form.get("statement") or "Reviewed and approved")
        flash("Entry signed. The signature is now part of the ledger.", "ok")
    except DomainError as err:
        flash(str(err), "error")
    return redirect(url_for("web.entry", entry_id=entry_id))


@bp.route("/lots")
@login_required
def lots():
    return render_template("lots.html", lots=db.session.query(Lot).order_by(Lot.id).all())


@bp.route("/lots/<code>")
@login_required
def lot(code: str):
    item = db.session.query(Lot).filter_by(code=code).first() or abort(404)
    return render_template("lot.html", lot=item, ancestors=services.ancestors(item),
                           descendants=services.descendants(item),
                           mermaid=services.lineage_mermaid(item))


@bp.route("/ledger")
@login_required
def ledger_page():
    result = ledger.verify_chain()
    blocks = (db.session.query(LedgerBlock).order_by(LedgerBlock.index.desc())
              .limit(200).all())
    return render_template("ledger.html", result=result, blocks=blocks,
                           roots=ledger.daily_merkle_roots())
