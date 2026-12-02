"""Origin-check middleware (ADR-005 §3.5) and the optional CORS list."""

from __future__ import annotations

import pytest

from aity_web.api import create_app
from aity_web.api.settings import Settings

from _api_fixtures import client_for, make_runtime

pytestmark = pytest.mark.asyncio

OWN = "https://test"


@pytest.fixture
def app():
    app = create_app(Settings(), runtime=make_runtime())

    async def change():
        return {"changed": True}

    for method in ("POST", "PUT", "PATCH", "DELETE"):
        app.add_api_route("/api/v1/thing", change, methods=[method], name=f"thing_{method}")
    return app


async def _send(app, method, headers):
    async with client_for(app) as client:
        return await client.request(method, "/api/v1/thing", headers=headers)


def _refused(response):
    assert response.status_code == 403, response.text
    assert response.json() == {
        "error": {"code": "origin_check_failed", "message": "Cross-site requests are not allowed."}
    }


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_cross_site_state_change_refused(app, method):
    _refused(await _send(app, method, {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.org"}))


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_same_origin_passes(app, method):
    response = await _send(app, method, {"Sec-Fetch-Site": "same-origin", "Origin": OWN})
    assert response.status_code == 200


async def test_header_less_client_passes(app):
    assert (await _send(app, "POST", {})).status_code == 200


async def test_sec_fetch_site_same_origin_alone_passes(app):
    assert (await _send(app, "POST", {"Sec-Fetch-Site": "same-origin"})).status_code == 200


async def test_own_origin_without_sec_fetch_site_passes(app):
    assert (await _send(app, "POST", {"Origin": OWN})).status_code == 200
    assert (await _send(app, "POST", {"Origin": "https://TEST:443"})).status_code == 200


async def test_sibling_subdomain_refused(app):
    # SameSite=Lax would send the cookie here; the Origin check does not
    _refused(await _send(app, "POST", {"Sec-Fetch-Site": "same-site", "Origin": "https://x.test"}))


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.org"},
        {"Origin": "null"},
        {"Origin": "http://test"},  # other scheme is another origin
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "none"},
        {"Sec-Fetch-Site": "same-site", "Origin": "garbage"},
    ],
)
async def test_other_or_missing_origin_refused(app, headers):
    _refused(await _send(app, "POST", headers))


async def test_safe_methods_are_not_checked(app):
    async with client_for(app) as client:
        response = await client.get(
            "/api/v1/health", headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.org"}
        )
    assert response.status_code == 200


async def test_no_cors_by_default(app):
    async with client_for(app) as client:
        response = await client.options(
            "/api/v1/thing",
            headers={"Origin": "https://ui.example.org", "Access-Control-Request-Method": "POST"},
        )
    assert "access-control-allow-origin" not in response.headers


async def test_cors_origin_is_allowed_and_trusted_by_origin_check():
    app = create_app(
        Settings(cors_origins=("https://ui.example.org",)), runtime=make_runtime()
    )

    async def change():
        return {}

    app.add_api_route("/api/v1/thing", change, methods=["POST"])
    async with client_for(app) as client:
        preflight = await client.options(
            "/api/v1/thing",
            headers={"Origin": "https://ui.example.org", "Access-Control-Request-Method": "POST"},
        )
        allowed = await client.post(
            "/api/v1/thing",
            headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://ui.example.org"},
        )
        refused = await client.post(
            "/api/v1/thing",
            headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.org"},
        )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "https://ui.example.org"
    assert preflight.headers["access-control-allow-credentials"] == "true"
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://ui.example.org"
    _refused(refused)
