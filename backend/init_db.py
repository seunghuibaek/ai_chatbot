"""
DB 초기화 스크립트 - 최초 1회 실행
  python init_db.py
"""
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from app.database import engine, Base
from app.models import AdminUser
from app.services.auth_service import hash_password
from sqlalchemy.orm import Session


def init():
    print("▶ 테이블 생성 중...")
    Base.metadata.create_all(bind=engine)
    print("  ✓ 테이블 생성 완료")

    with Session(engine) as db:
        exists = db.query(AdminUser).filter(AdminUser.username == "admin").first()
        if not exists:
            pw = hash_password("1111")
            user = AdminUser(
                username="admin",
                password_hash=pw,
                name="관리자",
                is_active=True,
            )
            db.add(user)
            db.commit()
            print("  ✓ 기본 관리자 계정 생성됨")
            print("    아이디: admin")
            print("    비밀번호: 1111")
            print("    ⚠️  최초 로그인 후 반드시 비밀번호를 변경하세요!")
        else:
            print("  ℹ  관리자 계정이 이미 존재합니다.")

    print("\n✅ 초기화 완료!")


if __name__ == "__main__":
    init()
