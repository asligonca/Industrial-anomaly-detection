import secrets
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Query, Security, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import InvalidTokenError, decode_access_token
from app.db.session import get_db
from app.models import User
from app.models.enums import UserRole
from app.schemas.common import Page

DbSession = Annotated[Session, Depends(get_db)]

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


class Pagination(BaseModel):
    """Liste uçlarının `?limit=&offset=` parametreleri."""

    limit: int
    offset: int


def get_pagination(
    limit: Annotated[int, Query(ge=1, le=200, description="Sayfa boyutu (en fazla 200)")] = 50,
    offset: Annotated[int, Query(ge=0, description="Atlanacak kayıt sayısı")] = 0,
) -> Pagination:
    """Sayfalama parametrelerini doğrular: varsayılan limit 50, en fazla 200."""
    return Pagination(limit=limit, offset=offset)


PaginationParams = Annotated[Pagination, Depends(get_pagination)]


def paginate(
    db: Session, stmt: Select[Any], pagination: Pagination, schema: type[BaseModel]
) -> Page[Any]:
    """Sorguyu sayfalar ve `{items, total, limit, offset}` zarfını döner."""
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.scalars(stmt.limit(pagination.limit).offset(pagination.offset)).all()
    return Page[schema](
        items=[schema.model_validate(row) for row in rows],
        total=total or 0,
        limit=pagination.limit,
        offset=pagination.offset,
    )


def user_from_token(db: Session, token: str | None) -> User:
    """Token'dan giriş yapmış kullanıcıyı yükler; başlıktan ya da `?token=`'dan gelen için ortak.

    Token yok, geçersiz ya da süresi dolmuşsa, kullanıcı yoksa ya da pasifse 401.
    """
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Oturum geçersiz ya da süresi dolmuş",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise unauthorized
    try:
        user_id = decode_access_token(token)
    except InvalidTokenError:
        raise unauthorized
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized
    return user


def get_current_user(db: DbSession, token: Annotated[str, Depends(oauth2_scheme)]) -> User:
    """`Authorization: Bearer` token'ından giriş yapmış kullanıcıyı yükler.

    Token geçersiz ya da süresi dolmuşsa, kullanıcı yoksa ya da pasifse 401.
    Yetki kararı token'daki role değil DB'deki role göre verilir.
    """
    return user_from_token(db, token)


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: UserRole) -> Callable[[User], User]:
    """Kullanıcının rolü verilenlerden biri değilse 403 veren bağımlılık üretir."""

    def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Bu işlem için yetkiniz yok")
        return user

    return checker


AdminUser = Annotated[User, Depends(require_role(UserRole.admin))]


internal_api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Dedektörle paylaşılan anahtar (`INTERNAL_API_KEY`)",
)


def require_internal_key(
    api_key: Annotated[str | None, Security(internal_api_key_header)] = None,
) -> None:
    """Dedektörün çağırdığı internal uçları korur.

    Sunucuda `INTERNAL_API_KEY` ayarlı değilse 503 (uçlar kapalı); başlık yok ya da yanlışsa 401.
    Karşılaştırma sabit sürede yapılır.
    """
    expected = settings.internal_api_key
    if not expected:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Internal uçlar kapalı: INTERNAL_API_KEY ayarlı değil"
        )
    if api_key is None or not secrets.compare_digest(
        api_key.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API anahtarı eksik ya da geçersiz")


InternalKey = Depends(require_internal_key)
