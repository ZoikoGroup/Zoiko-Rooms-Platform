from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import CamelModel


class ChatConversationRead(CamelModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageRead(CamelModel):
    id: int
    role: str
    content: str
    created_at: datetime


class ChatSendMessageRequest(CamelModel):
    content: str
    # Language the assistant should reply in (the chat's own picker); None keeps the default.
    language: Literal["EN", "DE", "FR", "ES", "PT"] | None = None


class ChatTranslateRequest(CamelModel):
    """Messages to show in another language when the chat language changes."""

    texts: list[str] = Field(max_length=40)
    language: Literal["EN", "DE", "FR", "ES", "PT"]


class ChatTranslateResponse(CamelModel):
    texts: list[str]
