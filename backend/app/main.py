from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.api.routes import alarms
from app.core.config import settings
from app.core.errors import UnhandledErrorMiddleware
from app.core.logging import install_token_log_filter

install_token_log_filter()

app = FastAPI(title=settings.app_name)
app.add_middleware(UnhandledErrorMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(alarms.router)


@app.get("/health")
def health():
    return {"status": "ok"}
