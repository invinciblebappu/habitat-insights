# 0003. Pilot runs the server on one laptop

Date: 2026-12-06 · Status: Accepted

## Context
The pilot has no hosting budget yet, but official exports must only exist after server verification, and no local export package may be created before verification.

## Decision
The pilot runs the same FastAPI + PostgreSQL/PostGIS + S3-compatible server in Docker on one laptop. Phones sync to it over local Wi-Fi or USB tethering. Hosting is decided after the pilot.

## Consequences
The verification rule holds from day one and moving to a hosted server needs configuration, not code. The laptop is a single point of failure during the pilot, so it needs a backup routine.
