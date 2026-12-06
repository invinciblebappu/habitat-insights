# HABITAT Insights server (pilot)

Publishes survey projects, receives immutable field records and photos from the Field app, verifies
datasets, and issues official exports only for verified data. For the pilot it runs on one laptop
(see `docs/adr/0003-pilot-server-on-laptop.md`); the same code moves to a hosted server later.

Stack: FastAPI, PostgreSQL 16 + PostGIS 3.4, S3-compatible object storage (MinIO), Alembic.

## Run the pilot server on a laptop

Needs Docker Desktop (Windows/macOS) or Docker Engine (Linux).

```bash
cd server
cp .env.example .env        # then replace every value in .env
docker compose up -d --build
curl http://localhost:8000/health
```

- API docs: http://localhost:8000/docs
- Phones on the same Wi-Fi reach the server at `http://<laptop-ip>:8000`. Find the IP with
  `ipconfig` (Windows) or `ip addr` (Linux). Allow port 8000 through the laptop firewall.
- After every pilot account is created, set `HABITAT_ALLOW_REGISTRATION=false` in `.env` and run
  `docker compose up -d` again.
- Back up daily during fieldwork with `./backup.sh`, and copy `server/backups/` to an external drive.

Traffic between phones and the laptop is plain HTTP on the local network. That is acceptable for a
closed pilot network; a hosted server must sit behind HTTPS.

## How data flows

| Step | Endpoint | Who |
| --- | --- | --- |
| Create account, log in | `POST /auth/register`, `POST /auth/token`, `POST /auth/refresh` | Everyone |
| Register a phone | `POST /devices` | Each surveyor, once per phone |
| Publish a project or a new version | `POST /projects/publish` (multipart: `project`, `protocol`, `checklist`) | Owner, manager |
| Add people | `PUT /projects/{id}/members` | Owner, manager (only the owner grants owner/manager) |
| Download the project package | `GET /projects/{id}/versions/{v}/package` | Any member |
| Upload records | `POST /projects/{id}/records` | Owner, manager, surveyor |
| Upload photo bytes | `PUT /projects/{id}/photos/{photo_id}` | Owner, manager, surveyor |
| Sync dashboard | `GET /projects/{id}/status` | Any member |
| Verify the dataset | `POST /projects/{id}/verify` | Owner, manager |
| Official export | `GET /projects/{id}/verifications/{vid}/export` | Owner, manager, analyst |
| Audit trail | `GET /projects/{id}/audit` | Owner, manager |

## Integrity guarantees

- **Published versions never change.** A new version must have a higher semantic version. Permanent
  plots keep their code and location across versions; new plots can be added.
- **Plots are checked spatially** on publish: inside the study area, outside exclusion zones; plots
  outside their stratum produce a warning.
- **Records are append-only.** Every record is checked against the contracts (schema, hash, protocol
  values, checklist taxa, event order, revisions) before it is stored. Re-sending an identical record
  is a harmless duplicate; a different record with the same ID is rejected. PostgreSQL triggers block
  `UPDATE`, `DELETE` and `TRUNCATE` on field records, photos, project versions, verifications and the
  audit log, so not even a bug in the API can change them.
- **Devices are bound to accounts.** A record is accepted only if its device is registered to both
  the uploader and the surveyor who made it, so a shared phone works and an unknown one does not.
- **Photos must match** the SHA-256 their record declared, and are only accepted for declared photos.
- **Verification** replays every contract rule over the whole dataset, applies revisions, requires
  every blocking QC flag to be resolved, checks every photo arrived, and recomputes each event's
  distance from its planned plot with PostGIS. A verified result freezes a manifest (record IDs and
  hashes, photo hashes) with its own hash.
- **Official export** exists only for a verified result and contains exactly the manifest's records,
  unmodified, plus photos, the published project files, the manifest and a README. Every file is
  re-checked against its hash while the export is built. There is no export of unverified data.

## Develop and test

Tests need PostgreSQL with PostGIS. Each test runs in a fresh database cloned from a migrated
template, so the append-only triggers are tested for real.

```bash
python -m pip install -e ../tools -e ".[test]"
export HABITAT_TEST_ADMIN_URL=postgresql+psycopg://postgres:postgres@localhost:5432/postgres
python -m pytest -q
```

Schema changes: edit `habitat_server/models.py`, then
`alembic revision --autogenerate -m "<what changed>"`, review the file, and check `alembic check`
passes. CI fails if the migrations and models disagree.

## Not in the pilot

Organisations, password reset, token revocation lists, rate limiting, the live sampling-adequacy
monitor, and HTTPS termination. These come with the hosted server.
