from fastapi import APIRouter, Depends

from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.modules.users.schemas import UserProfileOut

users_router = APIRouter(prefix="/me", tags=["users"])


@users_router.get("", response_model=UserProfileOut)
async def get_me(
    principal: AuthenticatedPrincipal = Depends(get_current_user),
) -> UserProfileOut:
    return UserProfileOut(
        user_id=principal.user_id,
        email=principal.email,
        role=principal.role,
    )
