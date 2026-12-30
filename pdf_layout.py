"""Shared page-number footers for generated PDFs."""

from io import BytesIO


A4_WIDTH = 210 * 72 / 25.4
A4_HEIGHT = 297 * 72 / 25.4
FOOTER_HEIGHT = 30


def number_a4_pdf(pdf, *, fit_to_a4=False):
    """Number A4 pages, optionally fitting the source into a reserved content area."""
    from pypdf import PdfReader, PdfWriter, Transformation
    from reportlab.pdfgen.canvas import Canvas

    reader = PdfReader(BytesIO(pdf))
    total_pages = len(reader.pages)
    footer_pdf = BytesIO()
    canvas = Canvas(footer_pdf, pagesize=(A4_WIDTH, A4_HEIGHT))
    for number in range(1, total_pages + 1):
        canvas.setFont('Helvetica', 9)
        canvas.drawCentredString(A4_WIDTH / 2, FOOTER_HEIGHT / 2, f'{number} / {total_pages}')
        canvas.showPage()
    canvas.save()

    writer = PdfWriter()
    if reader.metadata:
        writer.add_metadata(reader.metadata)
    content_height = A4_HEIGHT - FOOTER_HEIGHT
    for original, footer in zip(reader.pages, PdfReader(footer_pdf).pages):
        if fit_to_a4:
            if original.rotation:
                original.transfer_rotation_to_content()
            box = original.mediabox
            width, height = float(box.width), float(box.height)
            scale = min(A4_WIDTH / width, content_height / height)
            transform = Transformation().translate(-float(box.left), -float(box.bottom))
            transform = transform.scale(scale).translate(
                (A4_WIDTH - width * scale) / 2,
                FOOTER_HEIGHT + (content_height - height * scale) / 2,
            )
            page = writer.add_blank_page(width=A4_WIDTH, height=A4_HEIGHT)
            page.merge_transformed_page(original, transform)
        else:
            page = writer.add_page(original)
        page.merge_page(footer)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
