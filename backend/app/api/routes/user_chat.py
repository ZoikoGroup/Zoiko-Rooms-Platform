"""User-facing chatbot routes — scoped to ``zoiko_user_token``."""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from groq import APIConnectionError, APIStatusError, RateLimitError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.correlation import get_correlation_id
from app.core.rate_limit import chat_limiter
from app.crud.audit import log_audit_event
from app.db.session import get_db
from app.models.chat import ChatConversation, ChatMessage
from app.models.user_account import UserAccount
from app.schemas.chat import (
    ChatConversationRead,
    ChatMessageRead,
    ChatSendMessageRequest,
    ChatTranslateRequest,
    ChatTranslateResponse,
)
from app.services.chat_service import (
    ChatServiceError,
    stream_assistant_reply,
    translate_texts,
)
from app.services.handoff import handoff_requested

router = APIRouter(prefix="/api/users/chat", tags=["user-chatbot"], dependencies=[Depends(get_current_user)])

MAX_HISTORY_MESSAGES = 12
TITLE_MAX_LENGTH = 60

logger = logging.getLogger("zoiko.chatbot")

ERR_NOT_CONFIGURED = "Assistant isn't configured yet. Contact support."
ERR_RATE_LIMITED = "Assistant is busy right now — try again in a few seconds."
ERR_NETWORK = "Lost connection to the assistant. Please retry."
ERR_GENERIC = "The assistant ran into a problem. Please try again."


def _log_failure(exc: Exception) -> None:
    logger.exception("user chatbot stream failed: %s", exc)


def _get_owned_conversation(db: Session, user: UserAccount, conversation_id: int) -> ChatConversation:
    conversation = db.get(ChatConversation, conversation_id)
    if not conversation or conversation.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


def _conversation_history(conversation: ChatConversation) -> list[dict]:
    """OpenAI/Groq-shaped message history. Tool traffic is intentionally not
    replayed -- only user/assistant text is needed for context."""
    messages: list[dict] = []
    for m in list(conversation.messages)[-MAX_HISTORY_MESSAGES:]:
        content = (m.content or "").strip()
        if not content:
            continue
        role = "assistant" if m.role == "assistant" else "user"
        messages.append({"role": role, "content": content})
    return messages


def _sse(event_type: str, payload: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"


@router.get("/conversations", response_model=list[ChatConversationRead])
def list_conversations(user: UserAccount = Depends(get_current_user), db: Session = Depends(get_db)):
    conversations = db.scalars(
        select(ChatConversation)
        .where(ChatConversation.user_id == user.id)
        .order_by(ChatConversation.updated_at.desc())
        .limit(50)
    )
    return [ChatConversationRead.model_validate(c) for c in conversations]


@router.post("/conversations", response_model=ChatConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(
    request: Request,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = ChatConversation(user_id=user.id)
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    log_audit_event(db, None, "user_chat.conversation.create", "chat_conversation", str(conversation.id), get_correlation_id(request), reason=f"user:{user.id}")
    return ChatConversationRead.model_validate(conversation)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: int,
    request: Request,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _get_owned_conversation(db, user, conversation_id)
    db.delete(conversation)
    db.commit()
    log_audit_event(db, None, "user_chat.conversation.delete", "chat_conversation", str(conversation_id), get_correlation_id(request), reason=f"user:{user.id}")


@router.get("/conversations/{conversation_id}/messages", response_model=list[ChatMessageRead])
def list_messages(
    conversation_id: int,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _get_owned_conversation(db, user, conversation_id)
    return [ChatMessageRead.model_validate(m) for m in conversation.messages]


@router.post("/translate", response_model=ChatTranslateResponse)
def translate_messages(payload: ChatTranslateRequest, user: UserAccount = Depends(get_current_user)):
    """Translate earlier chat messages when the user switches the chat language."""
    if any(len(t) > 8000 for t in payload.texts):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A message is too long to translate")
    if not chat_limiter.allow(f"user:{user.id}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please wait a moment.")
    try:
        return ChatTranslateResponse(texts=translate_texts(payload.texts, payload.language))
    except ChatServiceError as exc:
        logger.warning("user chat translate failed: %s", exc.log_detail or exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.post("/conversations/{conversation_id}/messages/stream")
def send_message_stream(
    conversation_id: int,
    payload: ChatSendMessageRequest,
    request: Request,
    user: UserAccount = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _get_owned_conversation(db, user, conversation_id)
    content = payload.content.strip()
    if not content:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Message content is required")

    # Per-user throttling of the streaming endpoint (not just relied on the
    # Groq provider's own limit) to bound cost and abuse.
    if not chat_limiter.allow(f"user:{user.id}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please wait a moment.")

    if conversation.title == "New conversation":
        conversation.title = content[:TITLE_MAX_LENGTH]
    user_message = ChatMessage(conversation_id=conversation.id, role="user", content=content)
    db.add(user_message)
    db.commit()

    history = _conversation_history(conversation)
    # Only passed when the chat picked a language, so the default call is unchanged.
    reply_options = {"language": payload.language} if payload.language else {}
    correlation_id = get_correlation_id(request)

    # Capture PKs into plain locals up front: after a rollback the ORM objects
    # are expired, and reading their attributes inside a failed transaction
    # would itself raise PendingRollbackError -- the very failure this stream
    # must survive.
    conversation_id_local = conversation.id
    user_id_local = user.id

    def event_stream():
        tool_calls_made: list[dict] = []

        def audit(action: str, reason: str, *, after_error: bool = False) -> None:
            # On an error path the session may hold a failed transaction, so
            # drop it first. On the success path a rollback would discard
            # earlier flushed audit rows, so it only happens after an error.
            # get_db never commits, so each audit row is committed here.
            if after_error:
                db.rollback()
            log_audit_event(
                db, None, action, "chat_conversation",
                str(conversation_id_local), correlation_id,
                reason=f"user:{user_id_local} {reason}",
            )
            db.commit()

        try:
            for event_type, data in stream_assistant_reply(db, user, history, **reply_options):
                if event_type == "tool":
                    tool_calls_made.append({"name": data["name"]})
                    yield _sse("tool", data)
                elif event_type == "done":
                    data_obj = data
                    blocks = data_obj["blocks"]
                    meta = data_obj.get("meta", {})
                    text_parts = [b["text"] for b in blocks if b["type"] == "text"]
                    final_text = "\n".join(p for p in text_parts if p.strip())
                    tool_results_made = [b for b in blocks if b["type"] == "tool_result"]
                    # If any tool in this turn errored, the session may hold a
                    # failed/abandoned transaction -- clear it before persisting
                    # the final assistant message so the INSERT cannot die with
                    # InFailedSqlTransaction/PendingRollbackError.
                    tool_failed = any(
                        isinstance(row, dict) and "error" in row
                        for b in tool_results_made
                        for row in b.get("result", [])
                    )
                    if tool_failed:
                        db.rollback()
                    assistant_message = ChatMessage(
                        conversation_id=conversation_id_local,
                        role="assistant",
                        content=final_text,
                        tool_calls_json=json.dumps(tool_calls_made, default=str),
                        tool_results_json=json.dumps(tool_results_made, default=str),
                        meta_json=json.dumps(meta),
                    )
                    db.add(assistant_message)
                    db.commit()
                    audit("user_chat.message", f"tools={[c['name'] for c in tool_calls_made]}")
                    guardrail = {
                        "risk": meta.get("risk"),
                        "risk_topic": meta.get("risk_topic"),
                        "action_tier": meta.get("action_tier"),
                        "determination_blocked": meta.get("determination_blocked", False),
                    }
                    if guardrail["determination_blocked"]:
                        audit("user_chat.guardrail.determination_blocked", f"tier={guardrail['action_tier']}")
                    yield _sse(
                        "done",
                        {
                            "messageId": assistant_message.id,
                            "content": final_text,
                            "guardrail": guardrail,
                            "handoffSuggested": handoff_requested(content),
                        },
                    )
                elif event_type == "text":
                    yield _sse("text", data)
                else:
                    yield _sse(event_type, data)
        except RateLimitError as exc:
            _log_failure(exc)
            audit("user_chat.error", "rate_limited", after_error=True)
            yield _sse("error", {"message": ERR_RATE_LIMITED})
        except APIConnectionError as exc:
            _log_failure(exc)
            audit("user_chat.error", "connection_failed", after_error=True)
            yield _sse("error", {"message": ERR_NETWORK})
        except ChatServiceError as exc:
            _log_failure(exc.log_detail or exc)
            audit("user_chat.error", f"config:{exc.log_detail[:80]}", after_error=True)
            yield _sse("error", {"message": str(exc) or ERR_NOT_CONFIGURED})
        except APIStatusError as exc:
            _log_failure(exc)
            audit("user_chat.error", f"provider_status:{exc.status_code}", after_error=True)
            message = (
                ERR_NOT_CONFIGURED
                if exc.status_code in (401, 403)
                else ERR_GENERIC
            )
            yield _sse("error", {"message": message})
        except Exception as exc:  # noqa: BLE001
            _log_failure(exc)
            audit("user_chat.error", f"unexpected:{type(exc).__name__}", after_error=True)
            yield _sse("error", {"message": ERR_GENERIC})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
