"""lab-notebook-ledger: a small ELN with a tamper-evident, hash-chained ledger."""

from __future__ import annotations

import os

from flask import Flask

from .models import db

__version__ = "0.1.0"


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    default_db = "sqlite:///" + os.path.join(app.instance_path, "lnl.db")
    app.config.update(
        SECRET_KEY=os.environ.get("LNL_SECRET_KEY", "dev-change-me"),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", default_db),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    if config:
        app.config.update(config)

    db.init_app(app)

    from . import api, auth, web
    from .cli import register_cli

    app.register_blueprint(auth.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(web.bp)
    register_cli(app)

    with app.app_context():
        db.create_all()
    return app
