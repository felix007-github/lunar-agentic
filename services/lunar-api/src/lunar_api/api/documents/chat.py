"""One persistent conversation per review case."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from lunar_api.api.documents.dependencies import get_store
from lunar_api.repositories.documents.store import ReviewCaseNotFound, Store
from lunar_api.schemas.documents.chat import ChatMessage, ChatMessageList, ChatMessageWrite

router = APIRouter(prefix="/api/review-cases/{review_case_id}/chat-messages", tags=["chat"])


@router.get("", response_model=ChatMessageList)
def list_chat_messages(
    review_case_id: str,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    before: Annotated[int | None, Query(ge=1)] = None,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> ChatMessageList:
    try:
        items, has_more = store.list_chat_messages(review_case_id, limit, before)
    except ReviewCaseNotFound:
        raise HTTPException(status_code=404, detail="Unknown review case") from None
    return ChatMessageList(items=items, has_more=has_more)


@router.get("/{message_id}", response_model=ChatMessage)
def get_chat_message(
    review_case_id: str,
    message_id: str,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> ChatMessage:
    try:
        message = store.get_chat_message(review_case_id, message_id)
    except ReviewCaseNotFound:
        raise HTTPException(status_code=404, detail="Unknown review case") from None
    if message is None:
        raise HTTPException(status_code=404, detail="Unknown chat message") from None
    return ChatMessage(**message)


@router.put("/{message_id}", response_model=ChatMessage)
def save_chat_message(
    review_case_id: str,
    message_id: Annotated[str, Path(min_length=1, max_length=100, pattern=r"^[\w-]+$")],
    body: ChatMessageWrite,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> ChatMessage:
    try:
        return ChatMessage(
            **store.save_chat_message(
                review_case_id,
                message_id,
                **body.model_dump(),
            )
        )
    except ReviewCaseNotFound:
        raise HTTPException(status_code=404, detail="Unknown review case") from None
