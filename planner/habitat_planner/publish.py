"""Publish a project package to a HABITAT Insights server."""

from __future__ import annotations

from pathlib import Path

import httpx


class PublishError(RuntimeError):
    pass


def publish_package(
    package_dir: str | Path,
    server: str,
    email: str,
    password: str,
    timeout: float = 60,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    pkg = Path(package_dir)
    with httpx.Client(base_url=server.rstrip("/"), timeout=timeout, transport=transport) as client:
        r = client.post("/auth/token", data={"username": email, "password": password})
        if r.status_code != 200:
            raise PublishError(f"login failed ({r.status_code}): {r.json().get('detail', r.text)}")
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        files = {
            name: (f"{name}.json", (pkg / f"{name}.json").read_bytes(), "application/json")
            for name in ("project", "protocol", "checklist")
        }
        r = client.post("/projects/publish", files=files, headers=headers)
        if r.status_code != 201:
            detail = (
                r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
            )
            if isinstance(detail, dict) and "problems" in detail:
                detail = "\n".join(detail["problems"])
            raise PublishError(f"server refused the project ({r.status_code}):\n{detail}")
        return r.json()
