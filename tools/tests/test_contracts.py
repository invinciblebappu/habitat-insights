"""Known-good examples pass; each known-bad mutation is caught."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent


from habitat_contracts.canonical import canonicalize, record_hash  # noqa: E402
from habitat_contracts.validate import validate  # noqa: E402

EXAMPLES = TOOLS.parent / "contracts" / "examples"


@pytest.fixture()
def workdir(tmp_path: Path) -> Path:
    for f in EXAMPLES.iterdir():
        shutil.copy(f, tmp_path / f.name)
    return tmp_path


def load_records(d: Path) -> list[dict]:
    return [json.loads(line) for line in (d / "records.example.jsonl").read_text().splitlines() if line.strip()]


def save_records(d: Path, recs: list[dict], rehash: bool = True) -> None:
    with (d / "records.example.jsonl").open("w") as fh:
        for r in recs:
            if rehash:
                r["hash"] = record_hash(r)
            fh.write(json.dumps(r) + "\n")


def run(d: Path) -> list[str]:
    return validate(d / "project.example.json", d / "records.example.jsonl").problems


def test_examples_are_valid(workdir: Path) -> None:
    assert run(workdir) == []


def test_canonical_json_sorts_keys_and_drops_whitespace() -> None:
    assert canonicalize({"b": 1, "a": [True, None, 1.5]}) == '{"a":[true,null,1.5],"b":1}'
    assert canonicalize(2.0) == "2"


def test_tampered_record_is_detected(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[1]["values"]["cover_pct"] = 90
    save_records(workdir, recs, rehash=False)
    assert any("hash does not match" in p for p in run(workdir))


def test_value_out_of_range(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[1]["values"]["cover_pct"] = 140
    save_records(workdir, recs)
    assert any("above maximum 100" in p for p in run(workdir))


def test_missing_required_value(workdir: Path) -> None:
    recs = load_records(workdir)
    del recs[1]["values"]["abundance"]
    save_records(workdir, recs)
    assert any("required field 'abundance'" in p for p in run(workdir))


def test_taxon_not_in_checklist(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[1]["taxon"]["checklist_taxon_id"] = "t-9999"
    save_records(workdir, recs)
    assert any("not in the checklist" in p for p in run(workdir))


def test_duplicate_species_in_quadrat(workdir: Path) -> None:
    recs = load_records(workdir)
    dup = copy.deepcopy(recs[1])
    dup["record_id"] = "01938a10-0000-7000-8000-000000002999"
    recs.insert(2, dup)
    save_records(workdir, recs)
    assert any("recorded twice" in p for p in run(workdir))


def test_unknown_plant_needs_five_photos(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[2]["taxon"] = {"morphospecies": "MS-001"}
    save_records(workdir, recs)
    assert any("missing photos" in p for p in run(workdir))


def test_taxon_cannot_be_both_named_and_morphospecies(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[1]["taxon"]["morphospecies"] = "MS-001"
    save_records(workdir, recs)
    assert run(workdir)


def test_observation_before_its_event(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[0], recs[1] = recs[1], recs[0]
    save_records(workdir, recs)
    assert any("has not been recorded before" in p for p in run(workdir))


def test_revision_of_unknown_record(workdir: Path) -> None:
    recs = load_records(workdir)
    recs[3]["revises"] = "01938a10-0000-7000-8000-00000000ffff"
    save_records(workdir, recs)
    assert any("revises unknown" in p for p in run(workdir))


def test_changed_protocol_file_breaks_project_hash(workdir: Path) -> None:
    proto = json.loads((workdir / "protocol.example.json").read_text())
    proto["name"] = "Edited after publishing"
    (workdir / "protocol.example.json").write_text(json.dumps(proto, indent=2))
    assert any("protocol_ref hash" in p for p in run(workdir))


def test_systematic_grid_needs_spacing(workdir: Path) -> None:
    proj = json.loads((workdir / "project.example.json").read_text())
    proj["sampling_design"]["type"] = "systematic_grid"
    (workdir / "project.example.json").write_text(json.dumps(proj))
    assert any("grid_spacing_m" in p for p in run(workdir))


def test_duplicate_plot_code(workdir: Path) -> None:
    proj = json.loads((workdir / "project.example.json").read_text())
    proj["plots"][1]["plot_code"] = proj["plots"][0]["plot_code"]
    (workdir / "project.example.json").write_text(json.dumps(proj))
    assert any("used more than once" in p for p in run(workdir))


def test_revisions_apply_to_original_without_mutating_it(workdir: Path) -> None:
    from habitat_contracts.revisions import effective_records

    recs = load_records(workdir)
    original_abundance = recs[2]["values"]["abundance"]
    eff = effective_records(recs)
    assert eff[recs[2]["record_id"]]["values"]["abundance"] == 11
    assert eff[recs[2]["record_id"]]["_revisions"] == [recs[3]["record_id"]]
    assert recs[2]["values"]["abundance"] == original_abundance
    assert recs[3]["record_id"] not in eff


def test_revision_cannot_change_identity_fields(workdir: Path) -> None:
    from habitat_contracts.revisions import effective_records

    recs = load_records(workdir)
    recs[3]["changes"] = [{"path": "/recorded_by", "new": "someone-else"}]
    with pytest.raises(ValueError):
        effective_records(recs)


def test_canonical_json_matches_shared_vectors() -> None:
    vectors = json.loads((TOOLS.parent / "contracts" / "test-vectors" / "canonical.json").read_text(encoding="utf-8"))
    for case in vectors["numbers"]:
        assert canonicalize(case["in"]) == case["out"], case
    for case in vectors["objects"]:
        assert canonicalize(case["in"]) == case["out"], case
