"""Dependency-free repository checks, not an Odoo installation test."""
import ast
import csv
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MODULES = sorted(ROOT.glob("matjari_*/__manifest__.py"))
assert MODULES, "No addons found"
for manifest in MODULES:
    values = ast.literal_eval(manifest.read_text(encoding="utf-8"))
    assert values["installable"] and values["depends"]
    for data in values.get("data", []):
        assert not data.endswith("ir.model.access.csv"), "Odoo 20 uses ir.access.csv"
        assert (manifest.parent / data).is_file(), data
    for py in manifest.parent.rglob("*.py"):
        ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
    for xml in manifest.parent.rglob("*.xml"):
        assert ET.parse(xml).getroot().tag == "odoo", xml
    for csv_path in manifest.parent.rglob("*.csv"):
        with csv_path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        assert rows and all(len(row) == len(rows[0]) for row in rows), csv_path
        if csv_path.name == "ir.access.csv":
            assert rows[0] == ["id", "name", "model_id", "group_id/id", "operation", "domain"], csv_path
            assert all(row[4] and row[4] == "".join(c for c in "crud" if c in row[4]) for row in rows[1:]), csv_path
            assert all(row[3] or row[5] for row in rows[1:]), "Unscoped global restriction"
        assert len({row[0] for row in rows[1:]}) == len(rows) - 1, csv_path
    print("Static checks passed:", manifest.parent.name)
