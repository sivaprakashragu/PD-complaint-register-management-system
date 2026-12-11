from __future__ import annotations

import csv
import io
from xml.sax.saxutils import escape

from flask import send_file
from reportlab.graphics.shapes import Circle, Drawing, Polygon
from reportlab.lib import colors, pagesizes
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def format_timestamp(value: str | None) -> str:
    """Format an ISO timestamp string into 'YYYY-MM-DD HH:MM' for display."""
    if not value:
        return ""
    return str(value)[:16].replace("T", " ")


def _build_police_crest() -> Drawing:
    """Create a centered vector police crest emblem for the complaint PDF header."""
    drawing = Drawing(56, 52)
    drawing.hAlign = "CENTER"
    navy = colors.HexColor("#1B365D")
    gold = colors.HexColor("#C9A227")
    crimson = colors.HexColor("#B22222")

    drawing.add(Circle(28, 25, 19, fillColor=navy, strokeColor=colors.HexColor("#0F2342"), strokeWidth=1.2))
    drawing.add(Circle(28, 25, 14, fillColor=colors.white, strokeColor=gold, strokeWidth=1.5))
    drawing.add(Circle(28, 25, 9, fillColor=navy, strokeColor=navy, strokeWidth=0.5))
    drawing.add(
        Polygon(
            [28, 33, 30.5, 27.5, 36, 25, 30.5, 22.5, 28, 17, 25.5, 22.5, 20, 25, 25.5, 27.5],
            fillColor=gold,
            strokeColor=colors.white,
            strokeWidth=0.4,
        )
    )
    drawing.add(
        Polygon(
            [22, 43, 24, 49, 28, 46, 32, 49, 34, 43],
            fillColor=crimson,
            strokeColor=navy,
            strokeWidth=0.6,
        )
    )
    return drawing


def _build_pdf_header(subtitle_note: str, styles) -> list:
    """Build the centered crest, motto, title, and emergency notice block."""
    motto_style = ParagraphStyle(
        "Motto",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#222222"),
    )
    form_title_style = ParagraphStyle(
        "FormTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        alignment=TA_CENTER,
        spaceBefore=8,
        spaceAfter=6,
        textColor=colors.black,
    )
    notice_style = ParagraphStyle(
        "Notice",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=12,
        alignment=TA_CENTER,
        spaceAfter=14,
        textColor=colors.HexColor("#222222"),
    )

    return [
        _build_police_crest(),
        Spacer(1, 4),
        Paragraph("Serving our communities to<br/>make them safer and stronger", motto_style),
        Paragraph("Online Complaint Form", form_title_style),
        Paragraph(
            f"{escape(subtitle_note)}  <font color='#C00000'>If you need urgent assistance please call 100 / 112</font>",
            notice_style,
        ),
    ]


def _build_complaint_form_tables(c: dict, styles) -> list:
    """Build the two-box police complaint form layout for a single complaint record."""
    border_color = colors.HexColor("#555555")
    cell_style = ParagraphStyle(
        "FormCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        alignment=TA_LEFT,
        textColor=colors.black,
    )
    bold_cell_style = ParagraphStyle(
        "FormCellBold",
        parent=cell_style,
        fontName="Helvetica-Bold",
    )
    section_header_style = ParagraphStyle(
        "SectionHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.black,
    )

    complaint_code = escape(str(c.get("complaint_code") or f"#{c.get('id', '')}"))
    submitted_at = escape(format_timestamp(c.get("created_at")) or "N/A")
    sla_deadline = escape(format_timestamp(c.get("sla_deadline")) or "N/A")
    name = escape(str(c.get("name", "")))
    email = escape(str(c.get("email", "")))
    contact = escape(str(c.get("contact", "")))
    ctype = escape(str(c.get("type", "")))
    priority = escape(str(c.get("priority") or "Medium"))
    description = escape(str(c.get("description", ""))).replace("\n", "<br/>")
    current_status = str(c.get("status", "Pending"))
    assigned_name = escape(str(c.get("assigned_staff_name") or "Unassigned"))
    remarks = escape(str(c.get("staff_remarks") or c.get("rejection_reason") or ""))

    status_lines = ["Status &amp; Department Action"]
    for option in ("Pending", "Verified", "Assigned", "In Process", "Resolved", "Closed", "Escalated"):
        marker = "<b>[X]</b>" if current_status == option else "[ ]"
        status_lines.append(f"{marker} {escape(option)}")
    if current_status in ("Rejected", "Cancelled", "Reopened"):
        status_lines.append(f"<b>[X]</b> {escape(current_status)}")
    status_html = "<br/>".join(status_lines)

    details_data = [
        [Paragraph("COMPLAINT DETAILS", section_header_style), ""],
        [
            Paragraph("Complaint or reference number", cell_style),
            Paragraph(complaint_code, cell_style),
        ],
        [
            Paragraph("Date(s) and Time(s) submitted", cell_style),
            Paragraph(submitted_at, cell_style),
        ],
        [
            Paragraph("Complainant full name", cell_style),
            Paragraph(name, cell_style),
        ],
        [
            Paragraph("Email address", cell_style),
            Paragraph(email, cell_style),
        ],
        [
            Paragraph("Contact number", cell_style),
            Paragraph(contact, cell_style),
        ],
        [
            Paragraph("Complaint category &amp; priority", cell_style),
            Paragraph(f"{ctype} &nbsp;|&nbsp; Priority: <b>{priority}</b>", cell_style),
        ],
        [
            Paragraph(
                f"What is your complaint about? (Details below)<br/><br/>{description}",
                cell_style,
            ),
            "",
        ],
        [
            Paragraph("What is the current status of your complaint?", cell_style),
            Paragraph(status_html, cell_style),
        ],
    ]

    details_table = Table(details_data, colWidths=[215, 290])
    details_table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (1, 0)),
                ("SPAN", (0, 7), (1, 7)),
                ("BOX", (0, 0), (-1, -1), 0.75, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 7), (1, 7), 8),
                ("BOTTOMPADDING", (0, 7), (1, 7), 14),
            ]
        )
    )

    summary_data = [
        [Paragraph("OFFICER / CASE RECORD SUMMARY (Official Use)", section_header_style), "", "", ""],
        [
            Paragraph("Reference ID", bold_cell_style),
            Paragraph("Assigned Officer", bold_cell_style),
            Paragraph("Status &amp; Priority", bold_cell_style),
            Paragraph("SLA Deadline", bold_cell_style),
        ],
        [
            Paragraph(complaint_code, cell_style),
            Paragraph(assigned_name, cell_style),
            Paragraph(f"{escape(current_status)} ({priority})", cell_style),
            Paragraph(sla_deadline, cell_style),
        ],
        [
            Paragraph("Official Remarks:", bold_cell_style),
            Paragraph(remarks or "Pending departmental review", cell_style),
            "",
            "",
        ],
    ]

    summary_table = Table(summary_data, colWidths=[105, 130, 120, 150])
    summary_table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (3, 0)),
                ("SPAN", (1, 3), (3, 3)),
                ("BOX", (0, 0), (-1, -1), 0.75, border_color),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, border_color),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 3), (-1, 3), 7),
                ("BOTTOMPADDING", (0, 3), (-1, 3), 7),
            ]
        )
    )

    return [details_table, Spacer(1, 0.22 * inch), summary_table]


def generate_pdf(complaints: list[dict], title: str):
    """Build and stream an official Police Complaint Form PDF response."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=pagesizes.A4,
        rightMargin=45,
        leftMargin=45,
        topMargin=36,
        bottomMargin=36,
    )

    elements = []
    styles = getSampleStyleSheet()

    if not complaints:
        elements.extend(_build_pdf_header(f"{title}.", styles))
        empty_table = Table(
            [[Paragraph("No complaints found for the selected criteria.", styles["Normal"])]],
            colWidths=[505],
        )
        empty_table.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#555555")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 12),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                ]
            )
        )
        elements.append(empty_table)
    else:
        for idx, complaint in enumerate(complaints):
            if idx > 0:
                elements.append(PageBreak())
            elements.extend(
                _build_pdf_header(
                    f"Official record for {title} (Police Department Complaint Management System).",
                    styles,
                )
            )
            elements.extend(_build_complaint_form_tables(complaint, styles))

    doc.build(elements)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="complaints_report.pdf",
        mimetype="application/pdf",
    )


def generate_csv_response(complaints: list[dict]):
    """Build and stream a CSV export of complaints."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "ID",
            "Complaint Code",
            "Name",
            "Email",
            "Contact",
            "Category",
            "Priority",
            "Status",
            "Escalated",
            "SLA Deadline",
            "Submitted At",
            "Description",
        ]
    )
    for c in complaints:
        writer.writerow(
            [
                c.get("id", ""),
                c.get("complaint_code", ""),
                c.get("name", ""),
                c.get("email", ""),
                c.get("contact", ""),
                c.get("type", ""),
                c.get("priority", "Medium"),
                c.get("status", ""),
                "Yes" if c.get("is_escalated") else "No",
                format_timestamp(c.get("sla_deadline")),
                format_timestamp(c.get("created_at")),
                c.get("description", ""),
            ]
        )

    mem = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    mem.seek(0)
    return send_file(
        mem,
        as_attachment=True,
        download_name="complaints_export.csv",
        mimetype="text/csv",
    )
