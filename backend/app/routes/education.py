from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import EducationContent

router = APIRouter(prefix="/api/education", tags=["education"])


@router.get("/contents", summary="교육 콘텐츠 목록",
            description="활성화된 교육 콘텐츠를 조회수 내림차순으로 반환합니다. category·content_type으로 필터링 가능합니다.")
async def get_contents(
    category: str = None,
    content_type: str = None,
    db: Session = Depends(get_db),
):
    query = db.query(EducationContent).filter(EducationContent.is_active == True)
    if category:
        query = query.filter(EducationContent.category == category)
    if content_type:
        query = query.filter(EducationContent.content_type == content_type)

    contents = query.order_by(EducationContent.view_count.desc()).all()
    return {"contents": [
        {
            "id": c.id,
            "title": c.title,
            "category": c.category,
            "content_type": c.content_type,
            "description": c.description,
            "content_url": c.content_url,
            "thumbnail_url": c.thumbnail_url,
            "duration_minutes": c.duration_minutes,
            "instructor": c.instructor,
            "view_count": c.view_count,
        }
        for c in contents
    ]}


@router.get("/categories", summary="교육 카테고리 목록",
            description="교육 콘텐츠의 고정 카테고리 목록을 반환합니다.")
async def get_categories():
    return {"categories": ["AI활용법", "SNS홍보", "고객관리", "세무·노무"]}


@router.post("/view/{content_id}", summary="교육 콘텐츠 조회수 기록",
             description="해당 콘텐츠의 view_count를 1 증가시킵니다. 존재하지 않는 ID면 무시하고 OK를 반환합니다.")
async def record_view(content_id: int, db: Session = Depends(get_db)):
    content = db.query(EducationContent).filter(EducationContent.id == content_id).first()
    if content:
        content.view_count = (content.view_count or 0) + 1
        db.commit()
    return {"message": "OK"}
