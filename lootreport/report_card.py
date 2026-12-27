"""Render report summaries locally, without network requests or external assets."""
from io import BytesIO

from .models import duration, totals


def compact(value):
    for divisor, suffix in ((1e12, 'T'), (1e9, 'B'), (1e6, 'M'), (1e3, 'K')):
        if abs(value) >= divisor:
            return f'{value / divisor:,.1f}'.rstrip('0').rstrip('.') + suffix
    return f'{value:,.1f}'.rstrip('0').rstrip('.')


def card_content(session):
    amounts = totals(session)
    return {
        'title': f"{session['zone_name']} • Loot Report",
        'identity': f"{session['family']} • {session['character']} ({session['class']})",
        'date': session['date'],
        'fields': [
            ('Profit / h', compact(amounts['net_per_hour']) + ' silver'),
            ('Total loot', compact(amounts['gross']) + ' silver'),
            ('Time', duration(session['seconds'])),
            ('Kills', f"{session['kills']:,}"),
            ('DPS (combat / total)', compact(session['damage']['combatDps']) + ' / ' + compact(session['damage']['timerDps'])),
        ],
        'footer': f"Report • {session['id']}",
    }


def _font(size, bold=False):
    from PIL import ImageFont
    name = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        # Pillow 10.1+ includes a scalable built-in font, including on minimal VPSes.
        return ImageFont.load_default(size=size)


def render_report_png(session):
    from PIL import Image, ImageDraw
    content = card_content(session)
    image = Image.new('RGB', (1200, 660), '#11151d')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 1187, 647), radius=24, fill='#1c222d', outline='#333d4d', width=2)
    draw.rounded_rectangle((12, 32, 19, 627), radius=3, fill='#e7b45a')

    def text(value, x, y, width, size, color='#f4f6fb', bold=False):
        value = ' '.join(str(value).split())
        font = _font(size, bold)
        while draw.textlength(value, font=font) > width and size > 22:
            size -= 1
            font = _font(size, bold)
        if draw.textlength(value, font=font) > width:
            while value and draw.textlength(value + '…', font=font) > width:
                value = value[:-1]
            value += '…'
        draw.text((x, y), value, font=font, fill=color)

    text(content['title'], 58, 48, 1084, 44, bold=True)
    text(content['identity'], 58, 124, 1084, 30, bold=True)
    text(content['date'], 58, 173, 1084, 25, '#a9b6ca')
    draw.line((58, 231, 1142, 231), fill='#333d4d', width=2)
    positions = [(58, 274, 350), (448, 274, 350), (838, 274, 304),
                 (58, 422, 350), (448, 422, 694)]
    for (label, value), (x, y, width) in zip(content['fields'], positions):
        text(label, x, y, width, 25, '#a9b6ca')
        text(value, x, y + 46, width, 39, bold=True)
    draw.line((58, 559, 1142, 559), fill='#333d4d', width=2)
    text(content['footer'], 58, 590, 1084, 22, '#a9b6ca')
    output = BytesIO()
    image.save(output, format='PNG')
    return output.getvalue()
