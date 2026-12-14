"""Session-based authentication with two roles: researcher and reviewer."""

from __future__ import annotations

from functools import wraps

from flask import (Blueprint, flash, g, jsonify, redirect, render_template, request, session,
                   url_for)

from .models import User, db

bp = Blueprint("auth", __name__)


@bp.before_app_request
def load_user() -> None:
    uid = session.get("uid")
    g.user = db.session.get(User, uid) if uid else None


def _wants_json() -> bool:
    return request.path.startswith("/api/")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            if _wants_json():
                return jsonify(error="authentication required"), 401
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


def role_required(role: str):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if g.user.role != role:
                if _wants_json():
                    return jsonify(error=f"{role} role required"), 403
                flash(f"This action requires the {role} role.", "error")
                return redirect(request.referrer or url_for("web.index"))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def _authenticate(username: str, password: str) -> User | None:
    user = db.session.query(User).filter_by(username=username).first()
    return user if user and user.check_password(password) else None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = _authenticate(request.form.get("username", ""), request.form.get("password", ""))
        if user:
            session.clear()
            session["uid"] = user.id
            return redirect(request.args.get("next") or url_for("web.index"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.post("/api/auth/login")
def api_login():
    data = request.get_json(silent=True) or {}
    user = _authenticate(data.get("username", ""), data.get("password", ""))
    if not user:
        return jsonify(error="invalid credentials"), 401
    session.clear()
    session["uid"] = user.id
    return jsonify(user=user.to_dict())


@bp.post("/api/auth/logout")
def api_logout():
    session.clear()
    return jsonify(ok=True)
