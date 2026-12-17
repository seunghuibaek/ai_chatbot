from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, Enum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base

class AdminUser(Base):
    __tablename__ = "admin_users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(50), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(100))
    is_active = Column(Boolean, default=True)
    is_locked = Column(Boolean, default=False)
    failed_attempts = Column(Integer, default=0)
    last_login = Column(DateTime)
    last_failed_login = Column(DateTime)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

class AllowedIP(Base):
    __tablename__ = "allowed_ips"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ip_address = Column(String(45), unique=True, nullable=False)
    description = Column(String(255))
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())

class FAQ(Base):
    __tablename__ = "faqs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    keywords = Column(String(1000))
    category = Column(String(100))
    service_type = Column(String(50), default="general")
    hit_count = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    created_by = Column(Integer, ForeignKey("admin_users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(100), nullable=False)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    service_type = Column(String(50), default="chat")
    used_faq = Column(Boolean, default=False)
    faq_id = Column(Integer, ForeignKey("faqs.id", ondelete="SET NULL"))
    response_time_ms = Column(Integer)
    ip_address = Column(String(45))
    ai_model = Column(String(100), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    feedback = relationship("Feedback", back_populates="conversation", uselist=False)


class Feedback(Base):
    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), unique=True)
    feedback_type = Column(Enum("like", "dislike", name="feedback_type", native_enum=False), nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    conversation = relationship("Conversation", back_populates="feedback")


class SupportProgram(Base):
    __tablename__ = "support_programs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    pbanc_sn = Column(String(50), unique=True, nullable=True, index=True)
    title = Column(String(500), nullable=False)
    organization = Column(String(200))
    category = Column(String(100))
    industry_type = Column(String(500))
    target_type = Column(String(500))
    description = Column(Text)
    support_amount = Column(String(200))
    application_period = Column(String(200))
    application_method = Column(Text)
    apply_url = Column(String(500))
    attach_url = Column(Text)
    contact_info = Column(String(300))
    project_executor = Column(String(300))
    source_url = Column(String(500))
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class EducationContent(Base):
    __tablename__ = "education_contents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(500), nullable=False)
    category = Column(String(100))
    content_type = Column(String(50))
    description = Column(Text)
    content_url = Column(String(500))
    thumbnail_url = Column(String(500))
    duration_minutes = Column(Integer)
    instructor = Column(String(200))
    is_active = Column(Boolean, default=True)
    view_count = Column(Integer, default=0)
    created_at = Column(DateTime, server_default=func.now())


class APIUsageLog(Base):
    __tablename__ = "api_usage_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    service_type = Column(String(50))
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    model_used = Column(String(100))
    used_faq = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())
