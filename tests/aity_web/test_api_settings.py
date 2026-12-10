"""Settings parsing: secret paths, database URL, CORS origins and the docs toggle."""

from __future__ import annotations

from pathlib import Path

import pytest

from aity_web.api.settings import (
    DEFAULT_MAX_UPLOAD_MB,
    MIB,
    Settings,
    SettingsError,
    normalize_origin,
)


def test_defaults_are_production_safe():
    s = Settings.from_env({})
    assert s == Settings()
    assert s.cors_origins == ()
    assert s.docs_enabled is False
    assert s.master_key_file is None and s.jwt_secret_file is None and s.database_url is None


def test_reads_paths_and_database_url():
    s = Settings.from_env({
        "AITY_MASTER_KEY_FILE": " ./var/secrets/master.key ",
        "AITY_JWT_SECRET_FILE": "./var/secrets/jwt_secret",
        "AITY_DATABASE_URL": " postgresql://a:b@h/db ",
    })
    assert s.master_key_file == Path("./var/secrets/master.key")
    assert s.jwt_secret_file == Path("./var/secrets/jwt_secret")
    assert s.database_url == "postgresql://a:b@h/db"


def test_blank_values_mean_unset():
    s = Settings.from_env({"AITY_MASTER_KEY_FILE": "  ", "AITY_DATABASE_URL": ""})
    assert s.master_key_file is None and s.database_url is None


@pytest.mark.parametrize("value", ["1", "true", "YES", " on "])
def test_docs_toggle_on(value):
    assert Settings.from_env({"AITY_API_DOCS": value}).docs_enabled is True


@pytest.mark.parametrize("value", ["", "0", "false", "No", "off"])
def test_docs_toggle_off(value):
    assert Settings.from_env({"AITY_API_DOCS": value}).docs_enabled is False


def test_docs_toggle_rejects_unclear_value():
    with pytest.raises(SettingsError, match="AITY_API_DOCS"):
        Settings.from_env({"AITY_API_DOCS": "maybe"})


def test_cors_origins_are_split_and_normalised():
    s = Settings.from_env(
        {"AITY_CORS_ORIGINS": "https://A.example.org, http://localhost:5173,,https://b.org:443"}
    )
    assert s.cors_origins == ("https://a.example.org", "http://localhost:5173", "https://b.org")


@pytest.mark.parametrize(
    "bad",
    ["*", "https://a.org/", "https://a.org/path", "a.org", "ftp://a.org", "https://u:p@a.org",
     "https://a.org?x=1", "null"],
)
def test_cors_origins_reject_anything_but_exact_origins(bad):
    with pytest.raises(SettingsError, match="AITY_CORS_ORIGINS"):
        Settings.from_env({"AITY_CORS_ORIGINS": bad})


def test_settings_constructor_checks_origins_too():
    with pytest.raises(SettingsError):
        Settings(cors_origins=("*",))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://aity.example.org", "https://aity.example.org"),
        ("http://LOCALHOST:80", "http://localhost"),
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("http://[::1]:5173", "http://[::1]:5173"),
        ("https://a.org:99999", None),
        ("null", None),
        ("", None),
    ],
)
def test_normalize_origin(value, expected):
    assert normalize_origin(value) == expected


def test_uploads_dir_and_upload_limit():
    s = Settings.from_env({"AITY_UPLOADS_DIR": " ./var/uploads ", "AITY_MAX_UPLOAD_MB": " 5 "})
    assert s.uploads_dir == Path("./var/uploads")
    assert s.max_upload_bytes == 5 * MIB
    assert Settings.from_env({}).max_upload_bytes == DEFAULT_MAX_UPLOAD_MB * MIB
    assert Settings.from_env({}).uploads_dir is None


@pytest.mark.parametrize("bad", ["0", "-1", "1.5", "ten", "201"])
def test_upload_limit_rejects_bad_values(bad):
    with pytest.raises(SettingsError, match="AITY_MAX_UPLOAD_MB"):
        Settings.from_env({"AITY_MAX_UPLOAD_MB": bad})


def test_upload_limit_checked_when_built_directly():
    with pytest.raises(SettingsError, match="upload limit"):
        Settings(max_upload_bytes=0)


def test_invite_code_file_and_log_level():
    s = Settings.from_env({"AITY_INVITE_CODE_FILE": " /run/secrets/invite_code ", "AITY_LOG_LEVEL": "debug"})
    assert s.invite_code_file == Path("/run/secrets/invite_code")
    assert s.log_level == "DEBUG"
    assert Settings.from_env({}).invite_code_file is None  # unset: registration open
    assert Settings.from_env({}).log_level == "INFO"


def test_log_level_rejects_unknown_values():
    with pytest.raises(SettingsError, match="AITY_LOG_LEVEL"):
        Settings.from_env({"AITY_LOG_LEVEL": "loud"})
    with pytest.raises(SettingsError):
        Settings(log_level="trace")
