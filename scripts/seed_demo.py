"""Populate the configured database with fictional demo data.

Usage: python scripts/seed_demo.py   (respects DATABASE_URL)
"""

from lnl import create_app
from lnl.seed import seed

if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        seed()
    print("Demo data loaded. Users: alice, bob (researcher), carol (reviewer). "
          "Password: demo1234")
