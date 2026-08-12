"""Identity resolution.

The user identity comes from the authenticated session on the server side. Any
user identity found in a request body is ignored. This is the most important rule
in the interface (Appendix E.1).

The real integration point is the existing TaskedIn login system; the connection
details are an open question in section 20 of the design doc. Until then the
session is resolved from a header that a development deployment sets, and that
path refuses to run unless it is explicitly enabled.
"""

from __future__ import annotations

import os

from fastapi import Header, HTTPException, status

DEV_IDENTITY_HEADER = "x-taskedin-dev-user"


def dev_mode_enabled() -> bool:
    return os.environ.get("TASKEDIN_DEV_AUTH", "").lower() in {"1", "true", "yes"}


async def current_user_id(
    dev_user: str | None = Header(default=None, alias=DEV_IDENTITY_HEADER),
) -> str:
    """Resolve the asking user's identity.

    Replaced by the TaskedIn session lookup once the login integration exists.
    The signature stays the same so no calling code changes.
    """
    if dev_mode_enabled():
        if not dev_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"development auth is enabled but no {DEV_IDENTITY_HEADER} header was sent",
            )
        return dev_user

    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "the TaskedIn login integration is not configured yet, so no request can be "
            "attributed to a user; refusing to answer rather than guessing an identity"
        ),
    )
