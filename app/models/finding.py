import uuid

from sqlalchemy import Column, Text, Integer, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.database import Base


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = {"schema": "scanner"}

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    scan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("scanner.scans.id", ondelete="CASCADE"),
        nullable=False
    )

    rule_id = Column(Text, nullable=False)
    severity = Column(Text, nullable=False)
    message = Column(Text, nullable=False)
    file_path = Column(Text, nullable=False)
    line_start = Column(Integer, nullable=False)

    scan = relationship("Scan", back_populates="findings")