from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload
from app.core.database import get_db
from app.core.deps import get_current_user, require_workspace_access
from app.models.auth import User
from app.models.chat import ChatMessage, ChatSession, Citation
from app.models.documents import Document
from app.schemas.chat import (
    ChatMessageOut,
    ChatQueryRequest,
    ChatQueryResponse,
    ChatSessionDetailOut,
    ChatSessionOut,
    CitationOut,
)
from app.services.llm import generate_grounded_answer
from app.services.retrieval import retrieve_workspace_evidence

router = APIRouter(tags=["Chat & RAG Search"])


@router.get("/clients/{client_id}/chat/sessions", response_model=list[ChatSessionOut])
def list_chat_sessions(
    client_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    sessions = (
        db.query(ChatSession)
        .filter(
            ChatSession.firm_id == ctx.firm.id,
            ChatSession.client_workspace_id == ctx.workspace.id,
            ChatSession.user_id == current_user.id,
        )
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    return [ChatSessionOut.model_validate(s) for s in sessions]


@router.post("/clients/{client_id}/chat/sessions", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
def create_chat_session(
    client_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    sess = ChatSession(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.workspace.id,
        user_id=current_user.id,
        title=f"{ctx.workspace.name} Chat",
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return ChatSessionOut.model_validate(sess)


@router.get("/clients/{client_id}/chat/sessions/{session_id}", response_model=ChatSessionDetailOut)
def get_chat_session(
    client_id: str,
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    sess = db.get(ChatSession, session_id)
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
    if (
        sess.firm_id != ctx.firm.id
        or sess.client_workspace_id != ctx.workspace.id
        or sess.user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: chat session belongs to another client workspace, firm, or user",
        )

    messages = (
        db.query(ChatMessage)
        .options(joinedload(ChatMessage.citations))
        .filter(
            ChatMessage.session_id == sess.id,
            ChatMessage.firm_id == ctx.firm.id,
            ChatMessage.client_workspace_id == ctx.workspace.id,
        )
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    return ChatSessionDetailOut(
        **ChatSessionOut.model_validate(sess).model_dump(),
        messages=[ChatMessageOut.model_validate(m) for m in messages],
    )


@router.post("/clients/{client_id}/chat", response_model=ChatQueryResponse)
def ask_workspace_question(
    client_id: str,
    payload: ChatQueryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)

    # Enforce strict client-scoped session isolation server-side
    if payload.session_id:
        sess = db.get(ChatSession, payload.session_id)
        if not sess:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
        if (
            sess.firm_id != ctx.firm.id
            or sess.client_workspace_id != ctx.workspace.id
            or sess.user_id != current_user.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-workspace or cross-user chat session reuse is forbidden",
            )
    else:
        short_title = payload.question.strip()[:64] or f"{ctx.workspace.name} Chat"
        sess = ChatSession(
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.workspace.id,
            user_id=current_user.id,
            title=short_title,
        )
        db.add(sess)
        db.flush()

    if payload.document_id:
        doc = db.get(Document, payload.document_id)
        if not doc or doc.firm_id != ctx.firm.id or doc.client_workspace_id != ctx.workspace.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Document filter does not belong to this client workspace",
            )

    retrieval_res = retrieve_workspace_evidence(
        db=db,
        firm_id=ctx.firm.id,
        workspace=ctx.workspace,
        query=payload.question,
        document_id=payload.document_id,
    )
    hits = retrieval_res["hits"]
    grounded = generate_grounded_answer(payload.question, hits)

    user_msg = ChatMessage(
        session_id=sess.id,
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.workspace.id,
        user_id=current_user.id,
        role="user",
        content=payload.question.strip(),
    )
    db.add(user_msg)
    db.flush()

    assistant_msg = ChatMessage(
        session_id=sess.id,
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.workspace.id,
        user_id=current_user.id,
        role="assistant",
        content=grounded.answer_text,
        cache_status=retrieval_res["cache_status"],
        retrieval_metadata_json={
            "cache_status": retrieval_res["cache_status"],
            "cache_backend": retrieval_res["cache_backend"],
            "cache_key": retrieval_res["cache_key"],
            "index_version": retrieval_res["index_version"],
            "provider_used": grounded.provider_used,
            "grounded": grounded.grounded,
            "candidate_count": len(hits),
        },
    )
    db.add(assistant_msg)
    db.flush()

    citation_rows: list[Citation] = []
    for c in grounded.citations:
        cit = Citation(
            message_id=assistant_msg.id,
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.workspace.id,
            document_id=c["document_id"],
            document_name=c["document_name"],
            page_number=c["page_number"],
            section_heading=c.get("section_heading"),
            supporting_passage=c["supporting_passage"],
            bbox_json=c.get("bbox_json"),
            score=c.get("score"),
        )
        db.add(cit)
        citation_rows.append(cit)

    db.commit()
    db.refresh(user_msg)
    db.refresh(assistant_msg)
    for cr in citation_rows:
        db.refresh(cr)

    return ChatQueryResponse(
        session_id=sess.id,
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.workspace.id,
        index_version=retrieval_res["index_version"],
        cache_status=retrieval_res["cache_status"],
        cache_backend=retrieval_res["cache_backend"],
        provider_used=grounded.provider_used,
        grounded=grounded.grounded,
        user_message=ChatMessageOut.model_validate(user_msg),
        assistant_message=ChatMessageOut(
            id=assistant_msg.id,
            session_id=assistant_msg.session_id,
            role=assistant_msg.role,
            content=assistant_msg.content,
            cache_status=assistant_msg.cache_status,
            retrieval_metadata_json=assistant_msg.retrieval_metadata_json,
            citations=[CitationOut.model_validate(c) for c in citation_rows],
            created_at=assistant_msg.created_at,
        ),
    )
