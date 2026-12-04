# Accounts and passwords

Signup takes a username and a password only: no email, no verification, no password reset in v1. Decisions are in ADR-005.

## Rules

- **Username:** 1–64 ASCII letters or digits, case-sensitive, unique.
- **Password:** 8–100 characters, no other rules. Characters are counted as typed; nothing is trimmed or normalised.
- Bad input is refused before any hashing, so it costs nothing. A taken username is reported as taken: signup cannot hide which names exist.

## Hashing

- libpass (the maintained passlib fork; it imports as `passlib`) with the `bcrypt_sha256` scheme. The SHA-256 step means every character counts, not just the first 72 bytes that bcrypt reads.
- The 100-character limit keeps passwords far below libpass's own 4096-byte input limit.
- Cost: 12 rounds in production, 5 in tests. It is a constructor argument, not an environment variable, so production cannot be lowered by mistake; values below 4 are refused.
- Hashing and checking run in a worker thread, never on the event loop, and never while a database transaction is open.

## Login

- An unknown username and a wrong password give the same error.
- When there is no user to check against (unknown name, a name that breaks the rules, a password outside 8–100 characters), the password is checked against a dummy hash made at startup with the same cost, so both failures take about the same time.
- A stored hash that cannot be read counts as a wrong password and is logged as an error.

## Upgrading old hashes

- After a correct password, a stored hash with a lower cost than the current setting is replaced by a new hash at the current cost, in its own short transaction. Raising the cost later therefore needs no reset or migration.
- A hash with a higher cost is never replaced, so a mistaken low setting cannot weaken stored hashes.
- If saving the new hash fails, only the error type is logged and the login still succeeds; the upgrade is tried again next time.

## Logging in and out

Tokens, the login cookie and logout are described in [login sessions](login-sessions.md). Login rate limiting is future work.
