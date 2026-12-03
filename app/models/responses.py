"""Small response schemas shared by several endpoints."""

from app.models.base import APLGLBaseModel


class OkResponse(APLGLBaseModel):
    """Returned by delete endpoints: `{"ok": true}`."""

    ok: bool


class ApiInfo(APLGLBaseModel):
    title: str
    description: str
    version: str


class Heartbeat(APLGLBaseModel):
    status: str
