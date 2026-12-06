"""Test setup. Needs a PostgreSQL server with PostGIS.

HABITAT_TEST_ADMIN_URL points at a database the tests can use to create and
drop databases (default: postgres on localhost:5432). Each test gets a fresh
database cloned from a migrated template, so append-only triggers are tested
for real and no test sees another's data.
"""

from __future__ import annotations

import copy
import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from habitat_contracts.canonical import record_hash

SERVER = Path(__file__).resolve().parents[1]
EXAMPLES = SERVER.parent / "contracts" / "examples"
ADMIN_URL = os.environ.get("HABITAT_TEST_ADMIN_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/postgres")
TEMPLATE = "habitat_test_template"


def _admin():
    return create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")


def _url_for(db_name: str) -> str:
    return make_url(ADMIN_URL).set(database=db_name).render_as_string(hide_password=False)


def _reset_caches() -> None:
    from habitat_server import config, db, storage

    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db._session_factory.cache_clear()
    storage.get_store.cache_clear()


@pytest.fixture(scope="session")
def template_db() -> Iterator[str]:
    admin = _admin()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEMPLATE}"'))
        conn.execute(text(f'CREATE DATABASE "{TEMPLATE}"'))
    os.environ["HABITAT_DATABASE_URL"] = _url_for(TEMPLATE)
    _reset_caches()
    cfg = Config(str(SERVER / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER / "migrations"))
    command.upgrade(cfg, "head")
    yield TEMPLATE
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEMPLATE}"'))


@pytest.fixture()
def client(template_db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    name = f"habitat_test_{uuid.uuid4().hex[:12]}"
    admin = _admin()
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}" TEMPLATE "{template_db}"'))
    monkeypatch.setenv("HABITAT_DATABASE_URL", _url_for(name))
    monkeypatch.setenv("HABITAT_STORAGE_BACKEND", "filesystem")
    monkeypatch.setenv("HABITAT_STORAGE_PATH", str(tmp_path / "objects"))
    monkeypatch.setenv("HABITAT_JWT_SECRET", "test-secret-test-secret-test-secret-42")
    _reset_caches()
    from habitat_server.db import get_engine
    from habitat_server.main import create_app

    with TestClient(create_app()) as c:
        yield c
    get_engine().dispose()
    _reset_caches()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


class Actor:
    def __init__(self, client: TestClient, email: str, name: str) -> None:
        self.client = client
        self.email = email
        r = client.post("/auth/register", json={"email": email, "display_name": name, "password": "correct horse battery"})
        assert r.status_code == 201, r.text
        self.id = r.json()["id"]
        r = client.post("/auth/token", data={"username": email, "password": "correct horse battery"})
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        self.device_id = str(uuid.uuid4())

    def register_device(self, device_id: str | None = None) -> str:
        device_id = device_id or self.device_id
        r = self.client.post("/devices", json={"device_id": device_id, "label": "test phone"}, headers=self.headers)
        assert r.status_code == 201, r.text
        return device_id

    def get(self, url: str, **kw):
        return self.client.get(url, headers=self.headers, **kw)

    def post(self, url: str, **kw):
        return self.client.post(url, headers=self.headers, **kw)

    def put(self, url: str, **kw):
        return self.client.put(url, headers={**self.headers, **kw.pop("headers", {})}, **kw)


def example_bundle() -> dict[str, bytes]:
    return {name: (EXAMPLES / f"{name}.example.json").read_bytes() for name in ("project", "protocol", "checklist")}


def publish(actor: Actor, bundle: dict[str, bytes] | None = None):
    bundle = bundle or example_bundle()
    files = {k: (f"{k}.json", v, "application/json") for k, v in bundle.items()}
    return actor.post("/projects/publish", files=files)


def example_records(surveyor: Actor, device_id: str | None = None) -> list[dict]:
    """The example records re-attributed to a real test account and device, and re-hashed."""
    device_id = device_id or surveyor.device_id
    out = []
    for line in (EXAMPLES / "records.example.jsonl").read_text().splitlines():
        rec = json.loads(line)
        rec["recorded_by"] = surveyor.id
        rec["device_id"] = device_id
        if rec["record_type"] == "survey_event":
            rec["surveyors"] = [surveyor.id]
        rec["hash"] = record_hash(rec)
        out.append(rec)
    return out


def rehash(rec: dict) -> dict:
    rec = copy.deepcopy(rec)
    rec["hash"] = record_hash(rec)
    return rec


PROJECT_ID = json.loads((EXAMPLES / "project.example.json").read_text())["project_id"]


@pytest.fixture()
def owner(client: TestClient) -> Actor:
    return Actor(client, "owner@example.org", "Owner")


@pytest.fixture()
def surveyor(client: TestClient, owner: Actor) -> Actor:
    s = Actor(client, "surveyor@example.org", "Surveyor")
    s.register_device()
    return s


@pytest.fixture()
def published(owner: Actor, surveyor: Actor) -> str:
    r = publish(owner)
    assert r.status_code == 201, r.text
    r = owner.put(f"/projects/{PROJECT_ID}/members", json={"email": surveyor.email, "role": "surveyor"})
    assert r.status_code == 200, r.text
    return PROJECT_ID
