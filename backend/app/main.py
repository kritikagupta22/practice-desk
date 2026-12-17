import logging
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.api.routes_auth import router as auth_router
from app.api.routes_chat import router as chat_router
from app.api.routes_clients import router as clients_router
from app.api.routes_documents import router as documents_router
from app.api.routes_firms import router as firms_router
from app.core.config import get_settings
from app.core.database import ensure_pgvector_extension, get_db
from app.core.deps import get_current_user
from app.models.auth import User
from app.services.seed import reset_demo_workspaces, seed_demo_tenants, user_is_demo_firm_admin

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_pgvector_extension()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Multi-tenant accounting practice document extraction and evidence-backed RAG SaaS",
    lifespan=lifespan,
)

# Never combine wildcard '*' origin with allow_credentials=True in production
_explicit_origins = [o for o in settings.cors_origin_list if o != "*"]
_allow_creds = bool(_explicit_origins) and ("*" not in settings.cors_origin_list)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_explicit_origins if _allow_creds else settings.cors_origin_list,
    allow_credentials=_allow_creds,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api"
app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(firms_router, prefix=API_PREFIX)
app.include_router(clients_router, prefix=API_PREFIX)
app.include_router(documents_router, prefix=API_PREFIX)
app.include_router(chat_router, prefix=API_PREFIX)


@app.get("/health", tags=["System"])
@app.get("/api/health", tags=["System"])
def health_check():
    return {"status": "ok"}


@app.get("/ready", tags=["System"])
@app.get("/api/ready", tags=["System"])
def readiness_check(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    return {"status": "ready"}


def _ensure_demo_mode_enabled() -> None:
    cfg = get_settings()
    if (
        (settings.APP_ENV.lower() == "production" and not settings.ENABLE_DEMO_SEED)
        or (cfg.APP_ENV.lower() == "production" and not cfg.ENABLE_DEMO_SEED)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo endpoint is disabled in production (set ENABLE_DEMO_SEED=true only for public demo environments)",
        )


@app.post("/api/system/seed-demo", tags=["System"])
def seed_demo_endpoint(db: Session = Depends(get_db)):
    _ensure_demo_mode_enabled()
    summary = seed_demo_tenants(db)
    return {"seeded": True, **summary}


@app.post("/api/system/reset-demo", tags=["System"])
def reset_demo_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Controlled demo reset clearing documents, jobs, chunks, chats, cache, and storage for demo workspaces only."""
    _ensure_demo_mode_enabled()
    if not user_is_demo_firm_admin(db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: demo firm OWNER or ADMIN authorization required to reset demo data",
        )
    return reset_demo_workspaces(db)
