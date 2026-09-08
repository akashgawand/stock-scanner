"""Upstox OAuth 2.0 routes.

The whole point of these four routes is that **the browser never sees a
credential**. Concretely:

* ``/start`` mints a single-use ``state``, stores it server-side with a short
  TTL and 302s the user to Upstox. The URL carries only the client *id*, the
  redirect URI and the state - never the secret.
* ``/callback`` burns the state (unknown, expired and already-used states are
  all rejected), exchanges the code for a token **server-side**, stores the
  token encrypted, and then 302s back to the web app with nothing but
  ``?upstox=connected`` or ``?upstox=error&code=...``. The authorization code
  and the access token never appear in a redirect URL, a response body or a log
  line - see :mod:`app.core.logging`, which redacts the auth routes' query
  strings.
* ``/status`` reports only what the UI needs to render a banner: connected,
  configured, when the token dies. Never the token.
* ``DELETE /connection`` forgets the token.

Errors on the callback are redirects rather than JSON, because the callback is
loaded by the *browser*: a JSON error page would strand the user on the API
origin with no way back. The machine-readable code travels in the query string
so the web app can explain what happened.
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import RedirectResponse

from app.api.deps import OAuthDep, SessionDep, SettingsDep, TokenStoreDep
from app.api.rate_limit import auth_rate_limit
from app.api.v1.schemas import AuthStatusResponse
from app.auth.upstox_oauth import consume_state, issue_state
from app.core.errors import AppError, ErrorCode
from app.db.repositories import OAuthStateRepo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/upstox", tags=["auth"])

#: Query parameter the web app reads after a redirect.
RESULT_PARAM = "upstox"


def _web_redirect(web_origin: str, result: str, code: str | None = None) -> RedirectResponse:
    """Redirect back to the UI carrying a short, non-secret status."""
    params = {RESULT_PARAM: result}
    if code:
        params["code"] = code
    return RedirectResponse(
        url=f"{web_origin.rstrip('/')}/?{urlencode(params)}",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/status", response_model=AuthStatusResponse, summary="Upstox connection state")
def upstox_status(store: TokenStoreDep) -> AuthStatusResponse:
    """Whether Upstox is configured, connected, and for how much longer."""
    snapshot = store.status()
    return AuthStatusResponse(
        connected=snapshot.connected,
        configured=snapshot.configured,
        expires_at=snapshot.expires_at,
        expires_in_seconds=snapshot.expires_in_seconds,
        needs_reconnect=snapshot.needs_reconnect,
        upstox_user_id=snapshot.upstox_user_id,
        connected_at=snapshot.connected_at,
    )


@router.get(
    "/start",
    status_code=status.HTTP_302_FOUND,
    dependencies=[Depends(auth_rate_limit)],
    summary="Begin the Upstox login",
    response_class=RedirectResponse,
)
def upstox_start(
    session: SessionDep,
    oauth: OAuthDep,
    settings: SettingsDep,
) -> RedirectResponse:
    """Mint a state and send the browser to the Upstox consent page."""
    repo = OAuthStateRepo(session)
    repo.purge_expired()
    state = issue_state(
        repo,
        ttl_seconds=settings.oauth_state_ttl_seconds,
        redirect_after=settings.web_origin,
    )
    url = oauth.build_authorization_url(state)
    logger.info("Starting Upstox authorization")
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get(
    "/callback",
    status_code=status.HTTP_302_FOUND,
    dependencies=[Depends(auth_rate_limit)],
    summary="Upstox redirects the browser back here",
    response_class=RedirectResponse,
)
async def upstox_callback(
    session: SessionDep,
    oauth: OAuthDep,
    store: TokenStoreDep,
    settings: SettingsDep,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    """Validate the state, exchange the code server-side, store the token."""
    if error:
        logger.warning("Upstox returned an authorization error")
        return _web_redirect(settings.web_origin, "error", str(ErrorCode.UPSTOX_OAUTH_FAILED))

    try:
        consume_state(OAuthStateRepo(session), state)
    except AppError as exc:
        logger.warning("Rejected Upstox callback: %s", exc.code)
        return _web_redirect(settings.web_origin, "error", str(exc.code))

    try:
        token = await oauth.exchange_code(code or "")
    except AppError as exc:
        logger.warning("Upstox token exchange failed: %s", exc.code)
        return _web_redirect(settings.web_origin, "error", str(exc.code))

    try:
        store.save_token(
            access_token=token.access_token,
            expires_at=token.expires_at,
            upstox_user_id=token.upstox_user_id,
            token_type=token.token_type,
            raw_metadata=token.raw,
        )
    except AppError as exc:
        logger.error("Could not store the Upstox token: %s", exc.code)
        return _web_redirect(settings.web_origin, "error", str(exc.code))

    logger.info("Upstox connected successfully")
    return _web_redirect(settings.web_origin, "connected")


@router.delete(
    "/connection",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth_rate_limit)],
    summary="Forget the stored Upstox token",
)
def upstox_disconnect(store: TokenStoreDep) -> Response:
    """Delete the stored token. Idempotent - disconnecting twice is fine."""
    store.disconnect()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
