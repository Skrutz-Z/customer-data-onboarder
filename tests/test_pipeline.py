import csv
import json
from pathlib import Path

import pytest
import yaml

from onboarder.cli import main
from onboarder.pipeline import PlanError, apply_plan, make_plan, unresolved
from onboarder.schema import Field, SchemaError, load_schema
from onboarder.table import TableError, read_table

EXAMPLES = Path(__file__).parent.parent / "examples"
FIELDS = [Field("id", required=True, unique=True), Field("joined", "date")]


def table(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "in.csv"
    path.write_bytes(text.encode(encoding))
    return read_table(path)


def test_ambiguous_dates_block_apply_until_decided(tmp_path):
    t = table(tmp_path, "id,joined\n1,03/04/2026\n2,05/06/2026\n")
    plan = make_plan(t, FIELDS)
    assert unresolved(plan) == ["joined.format"]
    with pytest.raises(PlanError, match="joined.format"):
        apply_plan(t, FIELDS, plan)
    plan["fields"]["joined"]["format"] = "dmy"
    clean, _, _ = apply_plan(t, FIELDS, plan)
    assert clean[0]["joined"].isoformat() == "2026-04-03"


def test_format_is_rechecked_when_a_person_changes_the_column(tmp_path):
    t = table(tmp_path, "id,joined,other\n1,25/04/2026,04/25/2026\n2,03/04/2026,05/06/2026\n")
    plan = make_plan(t, FIELDS)
    plan["fields"]["joined"] = {"column": "other", "format": "dmy"}
    with pytest.raises(PlanError, match="values fit mdy"):
        apply_plan(t, FIELDS, plan)
    del plan["fields"]["joined"]["format"]
    assert apply_plan(t, FIELDS, plan)[0][0]["joined"].isoformat() == "2026-04-25"


def test_every_row_is_accounted_for(tmp_path):
    t = table(
        tmp_path,
        "id,joined\n1,2026-01-01\n1,2026-01-01\n2,2026-01-02\n2,2026-01-03\n,2026-01-04\n"
        "3,soon\n4\n5,\n",
    )
    clean, quarantine, summary = apply_plan(t, FIELDS, make_plan(t, FIELDS))
    assert [r["id"] for r in clean] == ["1", "5"]
    assert {q["row"]: q["reasons"][0].split(" '")[0] for q in quarantine} == {
        3: "id: conflicting duplicates",
        4: "id: conflicting duplicates",
        5: "id: required value is missing",
        6: "joined: cannot read",
        7: "wrong number of cells",
    }
    assert summary["exact_duplicates_removed"] == 1
    assert summary["rows_in"] == 8


def test_plan_is_refused_when_the_file_changes_shape(tmp_path):
    plan = make_plan(table(tmp_path, "id,joined\n1,2026-01-01\n"), FIELDS)
    changed = table(tmp_path, "joined,id\n2026-01-01,1\n")
    with pytest.raises(PlanError, match="differ"):
        apply_plan(changed, FIELDS, plan)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"column": "nope"}, "unknown columns"),
        ({"column": "id"}, "used twice"),
        ({"column": "joined", "format": "ymd"}, "format must be"),
    ],
)
def test_bad_manual_edits_are_caught(tmp_path, entry, message):
    t = table(tmp_path, "id,joined\n1,2026-01-01\n")
    plan = make_plan(t, FIELDS)
    plan["fields"]["joined"] = entry
    with pytest.raises(PlanError, match=message):
        apply_plan(t, FIELDS, plan)


def test_reads_windows_encoding_and_semicolons(tmp_path):
    t = table(tmp_path, "id;name\r\n1;Jos\u00e9\r\n", encoding="cp1252")
    assert t.rows == [["1", "Jos\u00e9"]]


@pytest.mark.parametrize("text", ["id,name\n", "id,id\n1,2\n", "id,\n1,2\n"])
def test_unusable_files_are_refused(tmp_path, text):
    with pytest.raises(TableError):
        table(tmp_path, text)


@pytest.mark.parametrize("spec", [{"type": "money"}, {"type": "enum"}, {"requird": True}])
def test_schema_typos_are_errors(tmp_path, spec):
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump({"fields": {"x": spec}}))
    with pytest.raises(SchemaError):
        load_schema(path)


def test_example_through_the_cli(tmp_path, capsys):
    plan = tmp_path / "plan.yaml"
    args = [str(EXAMPLES / "acme_export.csv"), "--schema", str(EXAMPLES / "schema.yaml")]
    args += ["--plan", str(plan)]
    assert main(["plan", *args]) == 0
    assert main(["apply", *args, "--out", str(tmp_path / "out")]) == 2
    assert "decide these first" in capsys.readouterr().err

    decided = yaml.safe_load(plan.read_text(encoding="utf-8"))
    for entry in decided["fields"].values():
        if entry["column"] == "?":
            entry["column"] = entry["suggestion"]
        if entry.get("format") == "?":
            entry["format"] = "dmy"
    plan.write_text(yaml.safe_dump(decided), encoding="utf-8")
    assert main(["apply", *args, "--out", str(tmp_path / "out")]) == 0
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert (summary["rows_in"], summary["rows_clean"], summary["rows_quarantined"]) == (8, 3, 4)
    with (tmp_path / "out" / "clean.csv").open(encoding="utf-8") as f:
        assert next(csv.DictReader(f))["signup_date"] == "2026-04-03"


def test_benchmark_has_no_silent_mapping_errors():
    from onboarder.evaluate import generate, mapping_outcomes

    outcomes = mapping_outcomes([generate(seed, "test") for seed in range(15)])
    assert outcomes["wrong"] == 0
    assert outcomes["correct"] > 0
