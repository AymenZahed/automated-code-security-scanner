"""SQLAlchemy ORM model for scanner.scans."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import CheckConstraint, Column, DateTime, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.database import Base

VALID_SCAN_STATUSES = ("PENDING", "PROCESSING", "COMPLETED", "FAILED")


class Scan(Base):
    """Represents a submitted source-code scan job in scanner.scans."""

    __tablename__ = "scans"
    __table_args__ = (
        CheckConstraint(
            "length(trim(file_name)) BETWEEN 1 AND 255",
            name="scans_file_name_length_check",
        ),
        CheckConstraint(
            "length(trim(file_path)) BETWEEN 1 AND 1024",
            name="scans_file_path_length_check",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name="scans_status_check",
        ),
        Index("scans_status_idx", "status"),
        {"schema": "scanner"},
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    file_name = Column(Text, nullable=False)
    file_path = Column(Text, nullable=False, unique=True)
    status = Column(
        Text,
        nullable=False,
        default="PENDING",
        server_default=text("'PENDING'"),
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    findings = relationship(
        "Finding",
        back_populates="scan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
