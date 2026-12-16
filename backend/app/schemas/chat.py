from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class ChatQueryRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    session_id: Optional[str] = None
    document_id: Optional[str] = None


class CitationOut(BaseModel):
    id: str
    document_id: str
    document_name: str
    page_number: int
    section_heading: Optional[str] = None
    supporting_passage: str
    bbox_json: Optional[dict[str, Any]] = None
    score: Optional[float] = None

    model_config = {"from_attributes": True}


class ChatMessageOut(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    cache_status: Optional[str] = None
    retrieval_metadata_json: Optional[dict[str, Any]] = None
    citations: list[CitationOut] = []
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatSessionOut(BaseModel):
    id: str
    firm_id: str
    client_workspace_id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ChatSessionDetailOut(ChatSessionOut):
    messages: list[ChatMessageOut] = []


class ChatQueryResponse(BaseModel):
    session_id: str
    firm_id: str
    client_workspace_id: str
    index_version: int
    cache_status: str
    cache_backend: str
    provider_used: str
    grounded: bool
    user_message: ChatMessageOut
    assistant_message: ChatMessageOut
