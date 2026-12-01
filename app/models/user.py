from sqlmodel import Field

from app.models.base import APLGLBaseModel


class UserBase(APLGLBaseModel):
    username: str
    email: str | None = None
    name: str | None = None
    disabled: bool | None = None
    is_admin: bool | None = None
    edit_flights: bool | None = False
    edit_tournaments: bool | None = False
    edit_payments: bool | None = False


class User(UserBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    hashed_password: str = None


class UserCreate(UserBase):
    pass


class UserUpdate(APLGLBaseModel):
    username: str | None = None
    hashed_password: str | None = None
    email: int | None = None
    name: str | None = None
    disabled: bool | None = None
    is_admin: bool | None = None
    edit_flights: bool | None = None
    edit_tournaments: bool | None = None
    edit_payments: bool | None = None


class UserRead(UserBase):
    id: int


class UserWithToken(UserRead):
    id: int
    access_token: str
    access_token_expires_in: int
    token_type: str
