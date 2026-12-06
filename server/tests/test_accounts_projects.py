from __future__ import annotations

import io
import json
import uuid
import zipfile

from conftest import PROJECT_ID, Actor, example_bundle, publish

from habitat_contracts.canonical import file_hash


def test_register_login_and_me(client, owner: Actor) -> None:
    r = owner.get("/me")
    assert r.status_code == 200
    assert r.json()["email"] == "owner@example.org"


def test_wrong_password_and_duplicate_email(client, owner: Actor) -> None:
    r = client.post("/auth/token", data={"username": owner.email, "password": "wrong password!"})
    assert r.status_code == 401
    r = client.post("/auth/register", json={"email": "OWNER@example.org", "display_name": "x", "password": "another long pw"})
    assert r.status_code == 409


def test_refresh_token_cannot_be_used_as_access_token(client, owner: Actor) -> None:
    tokens = client.post("/auth/token", data={"username": owner.email, "password": "correct horse battery"}).json()
    assert client.get("/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}).status_code == 401
    r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    assert client.get("/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200


def test_publish_and_list(owner: Actor) -> None:
    r = publish(owner)
    assert r.status_code == 201, r.text
    assert r.json()["plots_added"] == 3
    projects = owner.get("/projects").json()
    assert projects == [
        {"id": PROJECT_ID, "code": "GRS", "name": "Example grassland quadrat survey", "role": "owner", "latest_version": "1.0.0"}
    ]


def test_same_version_cannot_be_published_twice(owner: Actor) -> None:
    assert publish(owner).status_code == 201
    r = publish(owner)
    assert r.status_code == 409
    assert "must be higher" in r.text


def test_non_member_cannot_see_or_publish(client, owner: Actor) -> None:
    assert publish(owner).status_code == 201
    stranger = Actor(client, "stranger@example.org", "Stranger")
    assert stranger.get(f"/projects/{PROJECT_ID}/versions").status_code == 404
    bundle = example_bundle()
    project = json.loads(bundle["project"])
    project["project_version"] = "1.1.0"
    bundle["project"] = json.dumps(project).encode()
    assert publish(stranger, bundle).status_code == 404


def test_invalid_bundle_is_rejected_with_reasons(owner: Actor) -> None:
    bundle = example_bundle()
    bundle["protocol"] = bundle["protocol"].replace(b"Grassland", b"Edited")
    r = publish(owner, bundle)
    assert r.status_code == 422
    assert any("protocol_ref hash" in p for p in r.json()["detail"]["problems"])


def test_plot_outside_study_area_is_rejected(owner: Actor) -> None:
    bundle = example_bundle()
    project = json.loads(bundle["project"])
    project["plots"][0]["location"]["coordinates"] = [74.5, 19.0]
    bundle["project"] = json.dumps(project).encode()
    r = publish(owner, bundle)
    assert r.status_code == 422
    assert "outside the study area" in r.text


def test_permanent_plot_cannot_move_in_a_new_version(owner: Actor) -> None:
    assert publish(owner).status_code == 201
    bundle = example_bundle()
    project = json.loads(bundle["project"])
    project["project_version"] = "1.1.0"
    project["plots"][0]["location"]["coordinates"] = [73.8020, 18.5020]
    bundle["project"] = json.dumps(project).encode()
    r = publish(owner, bundle)
    assert r.status_code == 409
    assert "cannot change its code or location" in r.text


def test_new_version_can_add_plots(owner: Actor) -> None:
    assert publish(owner).status_code == 201
    bundle = example_bundle()
    project = json.loads(bundle["project"])
    project["project_version"] = "1.1.0"
    project["plots"].append(
        {
            "plot_id": str(uuid.uuid4()),
            "plot_code": "GRS-S1-Q004",
            "stratum_id": "S1",
            "location": {"type": "Point", "coordinates": [73.8050, 18.5010]},
            "status": "planned",
        }
    )
    bundle["project"] = json.dumps(project).encode()
    r = publish(owner, bundle)
    assert r.status_code == 201, r.text
    assert r.json()["plots_added"] == 1
    versions = owner.get(f"/projects/{PROJECT_ID}/versions").json()
    assert [v["version"] for v in versions] == ["1.1.0", "1.0.0"]


def test_package_download_matches_its_hash(owner: Actor) -> None:
    assert publish(owner).status_code == 201
    r = owner.get(f"/projects/{PROJECT_ID}/versions/1.0.0/package")
    assert r.status_code == 200
    assert file_hash(r.content) == r.headers["X-Package-Hash"]
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert sorted(names) == ["checklist.example.json", "project.json", "protocol.example.json"]


def test_only_owner_grants_manager(client, owner: Actor, published: str, surveyor: Actor) -> None:
    manager = Actor(client, "manager@example.org", "Manager")
    assert owner.put(f"/projects/{published}/members", json={"email": manager.email, "role": "manager"}).status_code == 200
    third = Actor(client, "third@example.org", "Third")
    r = manager.put(f"/projects/{published}/members", json={"email": third.email, "role": "manager"})
    assert r.status_code == 403
    assert manager.put(f"/projects/{published}/members", json={"email": third.email, "role": "viewer"}).status_code == 200
    assert surveyor.put(f"/projects/{published}/members", json={"email": third.email, "role": "analyst"}).status_code == 403


def test_last_owner_cannot_be_demoted(owner: Actor, published: str) -> None:
    r = owner.put(f"/projects/{published}/members", json={"email": owner.email, "role": "viewer"})
    assert r.status_code == 409
