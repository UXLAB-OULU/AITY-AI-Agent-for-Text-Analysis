# Secrets: master key, JWT secret and invite code

The web service needs two secrets at startup (master key and JWT secret), plus the sign-up invite code when it is configured. Both are read from files, never from environment variables, so they stay out of `docker inspect` and the process environment.

| Secret | Default file | Override | Rule |
|---|---|---|---|
| Master key (encrypts stored API keys) | `/run/secrets/master.key` | `AITY_MASTER_KEY_FILE` | a valid Fernet key: 32 bytes, url-safe base64 |
| JWT secret (signs login tokens) | `/run/secrets/jwt_secret` | `AITY_JWT_SECRET_FILE` | at least 32 bytes, different from the master key |
| Invite code (sign-up, [accounts](authentication.md)) | none: unset = open registration | `AITY_INVITE_CODE_FILE` (production: `/run/secrets/invite_code`) | at least 20 characters of UTF-8 text |

## Fail fast

- All are loaded when the API starts (see [web API](web-api.md)). The service refuses to start if any configured file is missing, unreadable, empty or malformed. There is no fallback to a test cipher or a generated key.
- Surrounding whitespace (such as the trailing newline from `echo`) is ignored.
- Error messages name the file path and the reason, never the file's content.

## Production

The three files are generated once on the Pouta VM, into `/opt/aity/secrets/` on the VM's own disk (not the attached volume), owned by the backend's uid with mode 0600. docker compose mounts them read-only under `/run/secrets/`. Only `master.key` has an offline copy, in the operator's password manager. The commands are in the [runbook](runbook.md).

The database password is the exception to "files only": it is in `.env` on the VM, see [images and compose stack](deployment.md).

## Development and tests

Generate the three files (written to the gitignored `var/secrets/`, owner-only):

```
python scripts/generate_dev_secrets.py
```

Then point the app at them, for example in `.env`:

```
AITY_MASTER_KEY_FILE=./var/secrets/master.key
AITY_JWT_SECRET_FILE=./var/secrets/jwt_secret
# optional: makes local sign-up need the code, as in production
AITY_INVITE_CODE_FILE=./var/secrets/invite_code
```

The script keeps files that already exist and writes only the missing ones (so an older pair gains `invite_code`); `--force` replaces all three. Replacing the master key makes every stored API key unreadable (users enter them again); replacing the JWT secret logs everyone out.

Tests generate a new master key for each run and never use these files.

## Consequences of a change

- New master key: stored keys cannot be decrypted; each user sees "enter the key again". Rotation without this loss is future work (MultiFernet).
- New JWT secret: all login cookies become invalid. This is also the emergency switch for a leaked secret.
- New invite code: takes effect when the backend restarts; existing accounts are not affected.
