"""Fictional demo data: a small food-science project with traceable lots."""

from __future__ import annotations

from . import services
from .models import Project, User, db

DEMO_PASSWORD = "demo1234"


def seed() -> None:
    if db.session.query(Project).first():
        return
    alice = services.create_user("alice", DEMO_PASSWORD, "researcher", "Alice Romano")
    bob = services.create_user("bob", DEMO_PASSWORD, "researcher", "Bob Esposito")
    carol = services.create_user("carol", DEMO_PASSWORD, "reviewer", "Carol Ferri")

    proj = services.create_project(
        "FS-2025-01",
        "Shelf life of cold-pressed tomato purees",
        "Fictional study on oxidative stability and microbial load of tomato purees "
        "under different packaging atmospheres.",
    )
    exp1 = services.create_experiment(
        proj,
        alice,
        "Effect of modified atmosphere on lycopene retention",
        "Measure lycopene degradation over 28 days at 4 C in air vs. N2-flushed jars.",
        "lycopene, shelf life, modified atmosphere, HPLC",
    )
    exp2 = services.create_experiment(
        proj,
        bob,
        "Microbial load after mild pasteurisation",
        "Compare total viable counts after 70 C / 2 min vs. 85 C / 1 min treatments.",
        "microbiology, pasteurisation, TVC",
    )

    # Supply chain: raw tomatoes and salt -> puree batch -> two packaged lots
    raw_a = services.create_lot(
        alice,
        "RAW-TOM-0412",
        "San Marzano type tomatoes, field A",
        material="tomato",
        quantity=120,
        unit="kg",
        origin="Fictional Farm Coop, plot A",
    )
    raw_b = services.create_lot(
        alice,
        "RAW-TOM-0413",
        "Round tomatoes, field C",
        material="tomato",
        quantity=80,
        unit="kg",
        origin="Fictional Farm Coop, plot C",
    )
    salt = services.create_lot(
        alice,
        "ING-SALT-77",
        "Sea salt",
        material="NaCl",
        quantity=5,
        unit="kg",
        origin="Generic supplier",
    )
    puree = services.create_lot(
        alice,
        "PUR-2025-031",
        "Cold-pressed puree batch 31",
        material="tomato puree",
        quantity=150,
        unit="L",
        origin="Pilot plant line 2",
        experiment=exp1,
        parent_codes=[raw_a.code, raw_b.code, salt.code],
    )
    jar_air = services.create_lot(
        alice,
        "PKG-031-AIR",
        "Puree jars, air headspace",
        material="packaged puree",
        quantity=60,
        unit="jar",
        experiment=exp1,
        parent_codes=[puree.code],
    )
    services.create_lot(
        alice,
        "PKG-031-N2",
        "Puree jars, nitrogen flushed",
        material="packaged puree",
        quantity=60,
        unit="jar",
        experiment=exp1,
        parent_codes=[puree.code],
    )
    services.create_lot(
        bob,
        "PAS-031-70",
        "Pasteurised 70 C / 2 min",
        material="packaged puree",
        quantity=20,
        unit="jar",
        experiment=exp2,
        parent_codes=[jar_air.code],
    )
    services.add_lot_event(puree, alice, "qc.passed", "Brix 5.2, pH 4.31")
    services.add_lot_event(jar_air, alice, "storage.moved", "Cold room 2, shelf B")

    protocol = services.create_entry(
        exp1,
        alice,
        "protocol",
        "Lycopene extraction and HPLC",
        """\
## Materials
- 2 g puree sample, hexane/acetone/ethanol 2:1:1
- C30 column, 472 nm detection

## Steps
1. Homogenise sample for 30 s.
2. Extract with 20 mL solvent mix, 15 min in the dark.
3. Separate the hexane phase and inject 20 uL.
""",
        [{"name": "hplc-method.pdf", "media_type": "application/pdf", "size": 48213}],
    )
    obs = services.create_entry(
        exp1,
        alice,
        "observation",
        "Day 7 visual inspection",
        "Air headspace jars show slight darkening at the surface. N2-flushed jars unchanged.",
    )
    result = services.create_entry(
        exp1,
        alice,
        "result",
        "Lycopene retention at day 28",
        """\
| Atmosphere | Day 0 (mg/100 g) | Day 28 (mg/100 g) | Retention |
|---|---|---|---|
| Air | 9.8 | 7.1 | 72 % |
| N2  | 9.7 | 8.9 | 92 % |

Nitrogen flushing markedly reduced lycopene loss (fictional data).
""",
        [
            {
                "name": "chromatograms.zip",
                "media_type": "application/zip",
                "size": 1203344,
                "sha256": "4f2c7d0b9e5e1a8b3c6d2e7f0a1b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b",
            }
        ],
    )
    services.update_entry(
        obs,
        alice,
        body_md=obs.body_md + "\n\nPhotos stored in the shared drive, see attachment list.",
    )
    services.sign_entry(protocol, carol, "Method validated")
    services.sign_entry(result, carol, "Data checked against raw chromatograms")

    services.create_entry(
        exp2,
        bob,
        "protocol",
        "Total viable count (pour plate)",
        "Plate count agar, 30 C for 72 h, serial dilutions 10^-1 to 10^-4.",
    )
    db.session.commit()


def demo_users() -> list[User]:
    return db.session.query(User).order_by(User.id).all()
