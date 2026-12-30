"""Render plain text and Markdown as numbered A4 PDFs."""

import logging
import os
from io import BytesIO
from threading import Lock

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from markdown_pdf import render_markdown_pdf
from pdf_layout import number_a4_pdf


logger = logging.getLogger(__name__)
RENDER_LOCK = Lock()
CHINESE_FONT_PATHS = (
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
    '/System/Library/Fonts/PingFang.ttc',
    '/System/Library/Fonts/STHeiti Light.ttc',
    r'C:\Windows\Fonts\msyh.ttc',
    r'C:\Windows\Fonts\simsun.ttc',
)


def render_text_pdf(text, *, markdown=True, font_size=14):
    # ReportLab registers and maps fonts globally for both preview and upload.
    with RENDER_LOCK:
        font_name = 'Helvetica'
        for path in CHINESE_FONT_PATHS:
            if os.path.exists(path):
                try:
                    pdfmetrics.registerFont(TTFont('ChineseFont', path))
                except Exception as exc:
                    logger.warning("Failed to register font %s: %s", path, exc)
                    continue
                font_name = 'ChineseFont'
                break

        output = BytesIO()
        if markdown:
            render_markdown_pdf(text, output, font_name, font_size=font_size)
        else:
            render_plain_text(text, output, font_name, font_size)
        return number_a4_pdf(output.getvalue())


def render_plain_text(text, output, font_name, font_size):
    canvas = Canvas(output, pagesize=A4)
    width, height = A4
    margin = 20 * mm
    usable_width = width - 2 * margin
    line_height = font_size * 1.2

    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for character in paragraph:
            candidate = line + character
            if line and canvas.stringWidth(candidate, font_name, font_size) > usable_width:
                lines.append(line)
                line = character
            else:
                line = candidate
        lines.append(line)

    canvas.setFont(font_name, font_size)
    y = height - margin
    for line in lines:
        if y < margin:
            canvas.showPage()
            canvas.setFont(font_name, font_size)
            y = height - margin
        canvas.drawString(margin, y, line)
        y -= line_height
    canvas.save()
