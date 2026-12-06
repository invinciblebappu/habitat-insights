from __future__ import annotations

import io
import json
import uuid
import zipfile

import pytest
from conftest import Actor, example_records, rehash
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from habitat_contracts.canonical import file_hash

PHOTO = b"\xff\xd8\xff\xe0 fake jpeg bytes for tests \xff\xd9"


def upload(actor: Actor, project: str, records: list[dict]):
    return actor.post(f"/projects/{project}/records", json={"records": records})


def with_photo(records: list[dict]) -> tuple[list[dict], str]:
    """Attach one photo to the survey event and re-hash it."""
    photo_id = str(uuid.uuid4())
    event = records[0]
    event["photos"] = [
        {
            "photo_id": photo_id,
            "role": "quadrat_overview",
            "file_hash": file_hash(PHOTO),
            "taken_at": event["started_at"],
            "mime_type": "image/jpeg",
        }
    ]
    records[0] = rehash(event)
    return records, photo_id


def test_upload_is_idempotent(published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    r = upload(surveyor, published, records)
    assert r.status_code == 200, r.text
    assert (r.json()["accepted"], r.json()["rejected"]) == (4, 0)
    r = upload(surveyor, published, records)
    assert (r.json()["accepted"], r.json()["duplicates"]) == (0, 4)


def test_tampered_record_is_rejected(published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    records[0]["values"]["bare_ground_pct"] = 80  # changed after hashing
    r = upload(surveyor, published, records[:1])
    assert r.json()["results"][0]["status"] == "rejected"
    assert "hash does not match" in r.json()["results"][0]["problems"][0]


def test_stored_original_cannot_be_replaced(published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    assert upload(surveyor, published, records[:1]).json()["accepted"] == 1
    changed = dict(records[0], values={"grazing": "high", "bare_ground_pct": 15})
    r = upload(surveyor, published, [rehash(changed)])
    assert r.json()["results"][0]["status"] == "rejected"
    assert "send a revision" in r.json()["results"][0]["problems"][0]


def test_contract_rules_apply_on_the_server(published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    records[1]["values"]["cover_pct"] = 140
    r = upload(surveyor, published, [records[0], rehash(records[1])])
    results = r.json()["results"]
    assert results[0]["status"] == "accepted"
    assert results[1]["status"] == "rejected"
    assert any("above maximum" in p for p in results[1]["problems"])


def test_unregistered_device_is_rejected(published: str, surveyor: Actor) -> None:
    records = example_records(surveyor, device_id=str(uuid.uuid4()))
    r = upload(surveyor, published, records[:1])
    assert any("device_id is not registered" in p for p in r.json()["results"][0]["problems"])


def test_viewer_cannot_upload(client, owner: Actor, published: str, surveyor: Actor) -> None:
    viewer = Actor(client, "viewer@example.org", "Viewer")
    viewer.register_device()
    owner.put(f"/projects/{published}/members", json={"email": viewer.email, "role": "viewer"})
    assert upload(viewer, published, example_records(viewer)).status_code == 403


def test_shared_device_uploads_for_another_surveyor(client, owner: Actor, published: str, surveyor: Actor) -> None:
    second = Actor(client, "second@example.org", "Second")
    second.register_device(surveyor.device_id)
    owner.put(f"/projects/{published}/members", json={"email": second.email, "role": "surveyor"})
    r = upload(second, published, example_records(surveyor))
    assert r.json()["accepted"] == 4


def test_photo_upload_rules(published: str, surveyor: Actor) -> None:
    records, photo_id = with_photo(example_records(surveyor))
    url = f"/projects/{published}/photos/{photo_id}"
    jpeg = {"Content-Type": "image/jpeg"}
    assert surveyor.put(url, content=PHOTO, headers=jpeg).status_code == 404  # no record declares it yet
    assert upload(surveyor, published, records).json()["accepted"] == 4
    assert surveyor.put(url, content=b"other bytes", headers=jpeg).status_code == 422
    assert surveyor.put(url, content=PHOTO, headers={"Content-Type": "text/plain"}).status_code == 415
    assert surveyor.put(url, content=PHOTO, headers=jpeg).json()["status"] == "stored"
    assert surveyor.put(url, content=PHOTO, headers=jpeg).json()["status"] == "already_stored"


def test_export_only_after_verification(owner: Actor, published: str, surveyor: Actor) -> None:
    records, photo_id = with_photo(example_records(surveyor))
    upload(surveyor, published, records)

    failed = owner.post(f"/projects/{published}/verify").json()
    assert failed["status"] == "failed"
    assert any("has not been uploaded" in p["message"] for p in failed["problems"])
    assert owner.get(f"/projects/{published}/verifications/{failed['id']}/export").status_code == 409

    surveyor.put(f"/projects/{published}/photos/{photo_id}", content=PHOTO, headers={"Content-Type": "image/jpeg"})
    ok = owner.post(f"/projects/{published}/verify").json()
    assert ok["status"] == "verified", ok["problems"]
    r = owner.get(f"/projects/{published}/verifications/{ok['id']}/export")
    assert r.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    exported = [json.loads(line) for line in zf.read("records.jsonl").decode().splitlines()]
    assert exported == records  # originals, unchanged, in upload order
    assert zf.read(f"photos/{photo_id}.jpg") == PHOTO
    assert json.loads(zf.read("manifest.json"))["records"] == [[r["record_id"], r["hash"]] for r in records]
    assert "project/1.0.0/project.json" in zf.namelist()


def test_surveyor_cannot_verify_or_export(owner: Actor, published: str, surveyor: Actor) -> None:
    upload(surveyor, published, example_records(surveyor))
    assert surveyor.post(f"/projects/{published}/verify").status_code == 403
    v = owner.post(f"/projects/{published}/verify").json()
    assert surveyor.get(f"/projects/{published}/verifications/{v['id']}/export").status_code == 403


def test_records_after_verification_are_not_in_its_export(owner: Actor, published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    upload(surveyor, published, records[:2])
    v = owner.post(f"/projects/{published}/verify").json()
    assert v["status"] == "verified"
    upload(surveyor, published, records[2:])
    zf = zipfile.ZipFile(io.BytesIO(owner.get(f"/projects/{published}/verifications/{v['id']}/export").content))
    assert len(zf.read("records.jsonl").decode().splitlines()) == 2


def test_open_blocking_flag_fails_until_revised(owner: Actor, published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    records[1]["qc_flags"] = [{"rule_id": "dup_species", "severity": "block", "status": "open"}]
    records[1] = rehash(records[1])
    upload(surveyor, published, records)
    v = owner.post(f"/projects/{published}/verify").json()
    assert v["status"] == "failed"
    assert any("still open" in p["message"] for p in v["problems"])

    fix = rehash(
        {
            **records[3],
            "record_id": str(uuid.uuid4()),
            "revises": records[1]["record_id"],
            "reason": "Checked: not a duplicate.",
            "layer": "field",
            "changes": [{"path": "/qc_flags/0/status", "old": "open", "new": "resolved"}],
        }
    )
    assert upload(surveyor, published, [fix]).json()["accepted"] == 1
    assert owner.post(f"/projects/{published}/verify").json()["status"] == "verified"


def test_server_checks_distance_from_plot(owner: Actor, published: str, surveyor: Actor) -> None:
    records = example_records(surveyor)
    event = records[0]
    event["gps"]["location"]["coordinates"] = [73.8015, 18.5015]  # about 33 m north of the plot
    event["distance_from_plot_m"] = 1.0
    records[0] = rehash(event)
    upload(surveyor, published, records)
    v = owner.post(f"/projects/{published}/verify").json()
    assert v["status"] == "failed"
    messages = [p["message"] for p in v["problems"]]
    assert any("from its planned plot" in m for m in messages)
    assert any("device reported" in m for m in messages)


def test_field_records_are_append_only_in_the_database(published: str, surveyor: Actor) -> None:
    from habitat_server.db import get_engine

    upload(surveyor, published, example_records(surveyor))
    for sql in (
        "UPDATE field_records SET hash = 'x'",
        "DELETE FROM field_records",
        "TRUNCATE field_records CASCADE",
        "DELETE FROM audit_events",
    ):
        with get_engine().connect() as conn, pytest.raises(DBAPIError, match="append-only"):
            conn.execute(text(sql))


def test_status_and_audit(owner: Actor, published: str, surveyor: Actor) -> None:
    upload(surveyor, published, example_records(surveyor))
    status = owner.get(f"/projects/{published}/status").json()
    assert status["records"] == {"survey_event": 1, "species_observation": 2, "revision": 1}
    assert (status["plots_planned"], status["plots_visited"]) == (3, 1)
    actions = [e["action"] for e in owner.get(f"/projects/{published}/audit").json()]
    assert actions[:3] == ["project.published", "member.role_set", "records.uploaded"]
    assert surveyor.get(f"/projects/{published}/audit").status_code == 403
