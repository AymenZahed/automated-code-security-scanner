"""SQLAlchemy ORM model for scanner.findings."""

import uuid

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.database import Base

VALID_FINDING_SEVERITIES = ("low", "medium", "high", "critical")


class Finding(Base):
    """Represents a security finding detected during a scan in scanner.findings."""

    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint(
            "length(trim(rule_id)) BETWEEN 1 AND 255",
            name="findings_rule_id_length_check",
        ),
        CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="findings_severity_check",
        ),
        CheckConstraint(
            "length(trim(message)) BETWEEN 1 AND 5000",
            name="findings_message_length_check",
        ),
        CheckConstraint(
            "length(trim(file_path)) BETWEEN 1 AND 2048",
            name="findings_file_path_length_check",
        ),
        CheckConstraint(
            "line_start > 0",
            name="findings_line_start_check",
        ),
        Index("findings_scan_id_idx", "scan_id"),
        {"schema": "scanner"},
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    scan_id = Column(
        UUID(as_uuid=True),
        ForeignKey("scanner.scans.id", ondelete="CASCADE"),
        nullable=False,
    )

    rule_id = Column(Text, nullable=False)
    severity = Column(Text, nullable=False)
    message = Column(Text, nullable=False)
    file_path = Column(Text, nullable=False)
    line_start = Column(Integer, nullable=False)

    scan = relationship("Scan", back_populates="findings")
