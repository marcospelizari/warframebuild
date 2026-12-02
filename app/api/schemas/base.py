"""The HTTP error shape (G18)."""

from app.answers.schemas.base import ApiModel


class ApiError(ApiModel):
    code: str
    message: str
    field: str | None = None
