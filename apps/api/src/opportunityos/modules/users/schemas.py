from pydantic import BaseModel


class UserProfileOut(BaseModel):
    user_id: str
    email: str | None = None
    role: str
