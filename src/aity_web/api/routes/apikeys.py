"""The user's cloud-provider API keys (BYOK): store, list, read the mask, delete and check."""

from __future__ import annotations

from fastapi import APIRouter, Response

from aity_web.api.deps import ApiKeyServiceDep, CurrentUser
from aity_web.models.api import ApiKeyCheckOut, ApiKeyIn, ApiKeyOut, ErrorOut
from aity_web.repositories.base import NotFoundError

router = APIRouter(
    prefix="/apikeys", tags=["api keys"],
    responses={401: {"model": ErrorOut}, 422: {"model": ErrorOut}},
)


@router.post("", response_model=ApiKeyOut)
async def save_key(body: ApiKeyIn, user: CurrentUser, keys: ApiKeyServiceDep) -> ApiKeyOut:
    """Store or replace the key for a provider; no provider call, the key is not echoed."""
    info = await keys.set_key(user_id=user.id, provider=body.provider, api_key=body.api_key)
    return ApiKeyOut.model_validate(info)


@router.get("", response_model=list[ApiKeyOut])
async def list_keys(user: CurrentUser, keys: ApiKeyServiceDep) -> list[ApiKeyOut]:
    """List the stored keys as masks, ordered by provider; nothing is decrypted."""
    return [ApiKeyOut.model_validate(i) for i in await keys.list_keys(user_id=user.id)]


@router.get("/{provider}", response_model=ApiKeyOut, responses={404: {"model": ErrorOut}})
async def get_key(provider: str, user: CurrentUser, keys: ApiKeyServiceDep) -> ApiKeyOut:
    """Return the mask of one stored key; 404 if none is stored."""
    info = await keys.get_info(user_id=user.id, provider=provider)
    if info is None:
        raise NotFoundError(f"no {provider} key stored")
    return ApiKeyOut.model_validate(info)


@router.delete(
    "/{provider}", status_code=204, response_class=Response,
    responses={404: {"model": ErrorOut}, 409: {"model": ErrorOut}},
)
async def delete_key(provider: str, user: CurrentUser, keys: ApiKeyServiceDep) -> Response:
    """Delete the stored key for a provider; 404 if none is stored, 409 while a job of that provider waits or runs."""
    await keys.delete_key(user_id=user.id, provider=provider)
    return Response(status_code=204)


@router.post(
    "/{provider}/check", response_model=ApiKeyCheckOut,
    responses={
        400: {"model": ErrorOut}, 404: {"model": ErrorOut}, 409: {"model": ErrorOut},
        429: {"model": ErrorOut}, 502: {"model": ErrorOut}, 503: {"model": ErrorOut},
    },
)
async def check_key(provider: str, user: CurrentUser, keys: ApiKeyServiceDep) -> ApiKeyCheckOut:
    """Ask the provider whether the stored key works (a cheap model-list call)."""
    checked = await keys.check_key(user_id=user.id, provider=provider)
    return ApiKeyCheckOut(provider=checked)
