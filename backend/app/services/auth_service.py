from datetime import datetime, timedelta
from typing import Optional
import bcrypt
from datetime import UTC
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from app.models import AdminUser, AllowedIP
from app.config import settings

MAX_FAILED = 5
LOCKOUT_MINUTES = 30


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def create_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    payload = data.copy()
    expire = datetime.now(UTC) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    payload["exp"] = expire
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def verify_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None


def authenticate(
    db: Session, username: str, password: str, ip_address: str
) -> tuple[bool, str, Optional[dict]]:
    """Returns (success, message, token_data)."""
    user = db.query(AdminUser).filter(AdminUser.username == username).first()
    if not user:
        return False, "아이디 또는 비밀번호가 올바르지 않습니다.", None

    if not user.is_active:
        return False, "비활성화된 계정입니다. 관리자에게 문의하세요.", None

    if user.is_locked:
        if user.last_failed_login:
            expiry = user.last_failed_login + timedelta(minutes=LOCKOUT_MINUTES)
            if datetime.now(UTC) < expiry:
                remaining = int((expiry - datetime.now(UTC)).total_seconds() / 60) + 1
                return False, f"계정이 잠겼습니다. {remaining}분 후 다시 시도해주세요.", None
        user.is_locked = False
        user.failed_attempts = 0
        db.commit()

    if settings.ADMIN_IP_RESTRICTION:
        allowed = db.query(AllowedIP).filter(
            AllowedIP.ip_address == ip_address, AllowedIP.is_active == True
        ).first()
        if not allowed:
            return False, "허용되지 않은 IP 주소입니다.", None

    if not verify_password(password, user.password_hash):
        user.failed_attempts = (user.failed_attempts or 0) + 1
        user.last_failed_login = datetime.now(UTC)
        if user.failed_attempts >= MAX_FAILED:
            user.is_locked = True
            db.commit()
            return False, f"로그인 {MAX_FAILED}회 실패로 계정이 잠겼습니다. {LOCKOUT_MINUTES}분 후 다시 시도해주세요.", None
        remaining = MAX_FAILED - user.failed_attempts
        db.commit()
        return False, f"비밀번호가 올바르지 않습니다. ({remaining}회 남음)", None

    user.failed_attempts = 0
    user.last_login = datetime.now(UTC)
    db.commit()

    token = create_token({"sub": user.username, "user_id": user.id})
    return True, "로그인 성공", {"token": token, "username": user.username, "name": user.name}
