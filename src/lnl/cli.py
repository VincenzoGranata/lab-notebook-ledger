"""Command line interface: ``flask --app lnl <cmd>`` or the ``lnl`` entry point."""

from __future__ import annotations

import json
import sys

import click
from flask import Flask
from flask.cli import FlaskGroup

from . import ledger


def register_cli(app: Flask) -> None:
    @app.cli.command("verify")
    @click.option("--json", "as_json", is_flag=True, help="Print the raw result as JSON.")
    @click.option(
        "--no-records",
        is_flag=True,
        help="Only check the chain, not live records against snapshots.",
    )
    def verify_cmd(as_json: bool, no_records: bool) -> None:
        """Verify the ledger hash chain and pinpoint the first broken block."""
        result = ledger.verify_chain(check_records=not no_records)
        if as_json:
            click.echo(json.dumps(result.to_dict(), indent=2))
        elif result.ok:
            click.secho(f"OK  {result.blocks_checked} blocks, head {result.head_hash}", fg="green")
        else:
            click.secho("TAMPERING DETECTED", fg="red", bold=True)
            if result.broken_index is not None:
                click.echo(f"  broken block : #{result.broken_index}")
            click.echo(f"  reason       : {result.reason}")
            for item in result.drift:
                click.echo(
                    f"  drift        : {item['subject']} (last snapshot #{item['ledger_index']})"
                )
        sys.exit(0 if result.ok else 1)

    @app.cli.command("merkle")
    def merkle_cmd() -> None:
        """Print one Merkle root per day, ready for external anchoring."""
        for row in ledger.daily_merkle_roots():
            click.echo(
                f"{row['date']}  blocks #{row['first_index']}-#{row['last_index']}"
                f"  {row['merkle_root']}"
            )

    @app.cli.command("seed")
    def seed_cmd() -> None:
        """Load fictional demo data."""
        from .seed import seed

        seed()
        click.echo(
            "Demo data loaded. Users: alice/bob (researcher), carol (reviewer); password: demo1234"
        )

    @app.cli.command("create-user")
    @click.argument("username")
    @click.option("--role", type=click.Choice(["researcher", "reviewer"]), default="researcher")
    @click.password_option()
    def create_user_cmd(username: str, role: str, password: str) -> None:
        """Create a user account."""
        from .services import create_user

        create_user(username, password, role)
        click.echo(f"Created {role} {username}")


def main() -> None:
    from . import create_app

    FlaskGroup(create_app=create_app)()
