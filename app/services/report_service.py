
"""Services for generating security scan reports."""

import json
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


def generate_json_report(scan, findings):
    """
    Generate a JSON report from an existing scan and its findings.

    Args:
        scan: SQLAlchemy Scan object.
        findings: List of SQLAlchemy Finding objects.

    Returns:
        A JSON string containing the scan report.
    """

    report = {
        "scan_id": str(scan.id),
        "filename": scan.file_name,
        "status": scan.status,
        "created_at": scan.created_at.isoformat(),
        "total_findings": len(findings),
        "findings": [
            {
                "rule_id": finding.rule_id,
                "severity": finding.severity,
                "message": finding.message,
                "file_path": finding.file_path,
                "line_number": finding.line_start,
            }
            for finding in findings
        ],
    }

    return json.dumps(
        report,
        indent=4,
        ensure_ascii=False,
    )


def generate_pdf_report(scan, findings):
    """
    Generate a PDF report from an existing scan and its findings.

    Args:
        scan: SQLAlchemy Scan object.
        findings: List of SQLAlchemy Finding objects.

    Returns:
        Bytes containing the generated PDF.
    """

    buffer = BytesIO()

    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=2 * cm,
        leftMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        alignment=TA_CENTER,
        spaceAfter=20,
    )

    story = []

    # Report title
    story.append(
        Paragraph("Security Scan Report", title_style)
    )

    story.append(Spacer(1, 15))

    # Scan information
    story.append(
        Paragraph("Scan Information", styles["Heading2"])
    )

    scan_data = [
        ["Scan ID", escape(str(scan.id))],
        [
            "Filename",
            Paragraph(
                escape(str(scan.file_name)),
                styles["BodyText"],
            ),
        ],
        ["Status", escape(str(scan.status))],
        [
            "Created At",
            escape(scan.created_at.isoformat()),
        ],
        ["Total Findings", str(len(findings))],
    ]

    scan_table = Table(
        scan_data,
        colWidths=[4 * cm, 12 * cm],
    )

    scan_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 7),
        ])
    )

    story.append(scan_table)
    story.append(Spacer(1, 20))

    # Severity summary
    story.append(
        Paragraph("Severity Summary", styles["Heading2"])
    )

    severity_levels = [
        "critical",
        "high",
        "medium",
        "low",
    ]

    severity_data = [["Severity", "Count"]]

    for severity in severity_levels:
        count = sum(
            1
            for finding in findings
            if finding.severity.lower() == severity
        )

        severity_data.append([
            severity.upper(),
            str(count),
        ])

    severity_table = Table(
        severity_data,
        colWidths=[8 * cm, 8 * cm],
    )

    severity_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightblue),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("PADDING", (0, 0), (-1, -1), 7),
        ])
    )

    story.append(severity_table)
    story.append(Spacer(1, 20))

    # Finding details
    story.append(
        Paragraph("Finding Details", styles["Heading2"])
    )

    if not findings:
        story.append(
            Paragraph(
                "No security findings were detected.",
                styles["Normal"],
            )
        )

    else:
        for index, finding in enumerate(findings, start=1):

            rule_id = escape(str(finding.rule_id))

            story.append(
                Paragraph(
                    f"<b>Finding {index}: {rule_id}</b>",
                    styles["Heading3"],
                )
            )

            details = [
                [
                    "Severity",
                    escape(str(finding.severity).upper()),
                ],
                [
                    "Message",
                    Paragraph(
                        escape(str(finding.message)),
                        styles["BodyText"],
                    ),
                ],
                [
                    "File",
                    Paragraph(
                        escape(str(finding.file_path)),
                        styles["BodyText"],
                    ),
                ],
                [
                    "Line",
                    str(finding.line_start),
                ],
            ]

            finding_table = Table(
                details,
                colWidths=[4 * cm, 12 * cm],
            )

            finding_table.setStyle(
                TableStyle([
                    (
                        "BACKGROUND",
                        (0, 0),
                        (0, -1),
                        colors.whitesmoke,
                    ),
                    (
                        "GRID",
                        (0, 0),
                        (-1, -1),
                        0.5,
                        colors.grey,
                    ),
                    (
                        "VALIGN",
                        (0, 0),
                        (-1, -1),
                        "TOP",
                    ),
                    (
                        "PADDING",
                        (0, 0),
                        (-1, -1),
                        7,
                    ),
                ])
            )

            story.append(finding_table)
            story.append(Spacer(1, 12))

    # Generate PDF
    document.build(story)

    return buffer.getvalue()
