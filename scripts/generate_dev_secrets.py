#!/usr/bin/env python3
"""Generate a development master key, JWT secret and sign-up invite code as files (never for production)."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from collections.abc import Callable
from pathlib import Path

from cryptography.fernet import Fernet

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = REPO_ROOT / "var" / "secrets"

SECRETS: dict[str, tuple[str, Callable[[], bytes]]] = {
    "master.key": ("AITY_MASTER_KEY_FILE", Fernet.generate_key),
    "jwt_secret": ("AITY_JWT_SECRET_FILE", lambda: secrets.token_urlsafe(48).encode("ascii")),
    "invite_code": ("AITY_INVITE_CODE_FILE", lambda: secrets.token_urlsafe(24).encode("ascii")),
}


def write_secret(path: Path, data: bytes, *, replace: bool) -> None:
    """Write one secret file readable by the owner only; refuse to replace unless asked."""
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if replace else os.O_EXCL)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data + b"\n")
    os.chmod(path, 0o600)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Write a fresh Fernet master key (master.key), JWT secret (jwt_secret) and "
            "sign-up invite code (invite_code) for local development and tests. Files "
            "that already exist are kept. Production secrets are generated on the VM "
            "(docs/runbook.md), never with this script."
        ),
        epilog=(
            "Point the app at the files with AITY_MASTER_KEY_FILE, AITY_JWT_SECRET_FILE and "
            "(optionally) AITY_INVITE_CODE_FILE. Exit codes: 0 missing files written; "
            "1 every file already exists, or a file cannot be written; 2 usage error."
        ),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"directory for the files (default: {DEFAULT_OUT_DIR})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "replace every file; API keys stored with the old master key "
            "become unreadable and every login token becomes invalid"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Generate the missing files (all with --force) and print where they are; the secret
    values are never printed."""
    args = build_parser().parse_args(argv)
    out_dir: Path = args.out_dir.resolve()
    existing = {name for name in SECRETS if (out_dir / name).exists()}
    if len(existing) == len(SECRETS) and not args.force:
        print(f"error: every file already exists in {out_dir}; use --force to replace", file=sys.stderr)
        return 1
    to_write = list(SECRETS) if args.force else [n for n in SECRETS if n not in existing]
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in to_write:
            write_secret(out_dir / name, SECRETS[name][1](), replace=args.force)
    except OSError as exc:
        print(f"error: cannot write to {out_dir}: {exc.strerror or type(exc).__name__}", file=sys.stderr)
        return 1
    for name, (env, _) in SECRETS.items():
        note = "" if name in to_write else "  # kept"
        print(f"{env}={out_dir / name}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
