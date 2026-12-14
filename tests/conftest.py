import pytest

from lnl import create_app
from lnl.models import db
from lnl.seed import seed


@pytest.fixture()
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret",
        }
    )
    with app.app_context():
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def seeded(app):
    seed()
    return app


@pytest.fixture()
def client(seeded):
    return seeded.test_client()


def login(client, username, password="demo1234"):
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.get_json()
    return resp
