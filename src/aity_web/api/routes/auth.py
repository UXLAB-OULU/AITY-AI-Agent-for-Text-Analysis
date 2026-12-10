"""Account routes: register, login, the current user and logout (ADR-005 §3.4)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from aity_web.api.cookies import SESSION_COOKIE, clear_session_cookie, set_session_cookie
from aity_web.api.deps import AuthServiceDep, CurrentUser, RuntimeDep, user_from_token
from aity_web.api.tokens import create_token
from aity_web.models.api import AccountIn, ErrorOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register", status_code=201, response_model=UserOut,
    responses={403: {"model": ErrorOut}, 409: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)
async def register(
    body: AccountIn, response: Response, auth: AuthServiceDep, runtime: RuntimeDep
) -> UserOut:
    """Create an account and log it in (sets the session cookie); 403 without the invite code."""
    user = await auth.register(
        username=body.username, password=body.password, invite_code=body.invite_code
    )
    set_session_cookie(response, create_token(user.id, runtime.jwt_secret))
    return UserOut.from_domain(user)


@router.post("/login", response_model=UserOut, responses={401: {"model": ErrorOut}})
async def login(
    body: AccountIn, response: Response, auth: AuthServiceDep, runtime: RuntimeDep
) -> UserOut:
    """Check the password and set the session cookie; the token never appears in the body."""
    user = await auth.authenticate(username=body.username, password=body.password)
    set_session_cookie(response, create_token(user.id, runtime.jwt_secret))
    return UserOut.from_domain(user)


@router.get("/me", response_model=UserOut, responses={401: {"model": ErrorOut}})
async def me(user: CurrentUser) -> UserOut:
    """Return the logged-in user; the frontend calls this on page load (auto-login)."""
    return UserOut.from_domain(user)


@router.post("/logout", status_code=204, response_class=Response)
async def logout(request: Request, runtime: RuntimeDep) -> Response:
    """Revoke every earlier token of the user (all devices) and clear the cookie; always 204."""
    token = request.cookies.get(SESSION_COOKIE)
    user = await user_from_token(runtime, token) if token else None
    if user is not None:
        await runtime.auth_service.logout(user_id=user.id)
    response = Response(status_code=204)
    clear_session_cookie(response)
    return response
