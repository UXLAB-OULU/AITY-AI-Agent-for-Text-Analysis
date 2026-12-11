# Login sessions

After signup or login the browser holds a signed token in a cookie; every protected route reads it. Decisions are in ADR-005.

## Token

- A JWT signed with HS256 and the JWT secret (see [secrets](secrets.md)). The algorithm is fixed on both signing and checking, so a token cannot pick its own.
- Claims: the user id (`sub`), when it was issued (`iat`), when it expires (`exp`, 7 days later) and the issuer (`iss`, always `aity`). All four are required.
- The 7 days count from login. There is no refresh; after that the user logs in again.
- Clock differences of up to 30 seconds are tolerated when checking `iat` and `exp`.
- `iat` keeps its fraction of a second, so a logout revokes every token issued before it, even within the same second.

## Cookie

- Name `__Host-aity_session`; `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`, no `Domain`, 7 days.
- `HttpOnly` keeps the token away from JavaScript; the `__Host-` prefix pins it to the exact host.
- The token is never in a response body, and the API does not read an `Authorization` header in v1.
- Chrome and Firefox accept this cookie on plain `http://localhost`, so local development needs no HTTPS. Safari refuses every `Secure` cookie on plain HTTP; use another browser locally.

## Routes

| Route | Result |
|---|---|
| `POST /api/v1/auth/register` | 201, creates the account, sets the cookie (logged in); 403 `invalid_invite_code` without the right invite code when one is required ([accounts](authentication.md)) |
| `POST /api/v1/auth/login` | 200, sets a new cookie; wrong name or password gives 401 `invalid_credentials` |
| `GET /api/v1/auth/me` | 200 with the user, or 401 `not_authenticated`; the frontend calls it on page load |
| `POST /api/v1/auth/logout` | 204, clears the cookie and revokes the user's tokens; always succeeds |

All return `{id, username, created_at}` where there is a body.

## Who is logged in

Protected routes depend on one function that reads the cookie, checks the token and loads the user. It answers 401 `not_authenticated` when the cookie is missing, the token is invalid or expired, the user no longer exists, or the token was issued before the user's last logout. If a cookie was sent but is no good, the answer also tells the browser to delete it, since JavaScript cannot.

## Logout

Logout stores the current time as the user's `tokens_valid_after`. Every token issued before that moment is refused from then on, on every device. No list of revoked tokens is kept. Changing the JWT secret logs everyone out.

## Not here yet

Login rate limiting is future work: stock Caddy has no rate limiting, so it would go into the app or need a Caddy plugin (a custom Caddy build). Accepted for v1: sign-up needs the invite code, so only a closed group has accounts.
