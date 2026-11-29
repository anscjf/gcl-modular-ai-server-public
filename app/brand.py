"""Public product name and the preserved architectural monogram."""
from reportlab.pdfbase import pdfmetrics

BRAND_NAME = 'GCL modular AI'


def draw_wordmark(canvas, x, baseline, size=10):
    """Draw the GCL prefix, original AA/m mark, and product wordmark.

    Font registration belongs to the report caller. Coordinates below reproduce
    the existing SVG mark, whose path is intentionally unchanged.
    """
    canvas.saveState()
    canvas.setFillColorRGB(.125, .157, .196)
    canvas.setFont('GyeopKRBold', size)
    canvas.drawString(x, baseline, 'GCL')
    mark_x = x + pdfmetrics.stringWidth('GCL', 'GyeopKRBold', size) + size * .45
    scale = size / 20
    canvas.setStrokeColorRGB(.192, .369, .91)
    canvas.setLineWidth(2.8 * scale)
    path = canvas.beginPath()
    def point(px, py): return mark_x + px * scale, baseline - size * .2 + (28-py) * scale
    for segments in (((3,23),(3,5),(12,5),(12,23)), ((16,23),(16,5),(25,5),(25,23)), ((3,14),(12,14)), ((16,14),(25,14))):
        path.moveTo(*point(*segments[0]))
        for segment in segments[1:]: path.lineTo(*point(*segment))
    canvas.drawPath(path, stroke=1, fill=0)
    text_x = mark_x + 28 * scale + size * .45
    canvas.drawString(text_x, baseline, 'modular AI')
    end = text_x + pdfmetrics.stringWidth('modular AI', 'GyeopKRBold', size)
    canvas.restoreState()
    return end
