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
    from pathlib import Path
    name = 'Montserrat-Bold.otf' if bold else 'Montserrat-Regular.otf'
    return ImageFont.truetype(str(Path(__file__).parent / 'fonts' / name), size)


def render_report_png(session):
    """Square Canva-style card. Coordinates refer to visible text bounds."""
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (1024, 1024), '#111219')
    draw = ImageDraw.Draw(image)
    white, blue, muted, faint = '#ffffff', '#90d3fa', '#afb2bd', '#747882'

    def text(value, x, y, width, size, color=white, bold=False, spacing=0, right=False):
        value = ' '.join(str(value).split())
        def measure(value, font):
            return draw.textlength(value, font=font) + max(0, len(value)-1)*spacing
        font = _font(size, bold)
        while measure(value, font) > width and size > 12:
            size -= 1
            font = _font(size, bold)
        if measure(value, font) > width:
            while value and measure(value + '\u2026', font) > width:
                value = value[:-1]
            value += '\u2026'
        if right:
            x += width-measure(value, font)
        top = draw.textbbox((0, 0), value, font=font)[1]
        if not spacing:
            draw.text((x, y-top), value, font=font, fill=color)
        else:
            for char in value:
                draw.text((x, y-top), char, font=font, fill=color)
                x += draw.textlength(char, font=font)+spacing

    amounts = totals(session)
    text('LOOT REPORT', 76, 80, 350, 21, blue, True, 2)
    text(session['id'], 600, 80, 348, 17, faint, right=True)
    text(session['zone_name'], 76, 138, 872, 80, bold=True)
    identity = f"{session['family']}  \u2022  {session['character']} ({session['class']})"
    text(identity, 76, 240, 872, 31, muted)
    date = str(session['date']).replace(' ', '  \u00b7  ', 1)
    text(date, 76, 282, 872, 23, faint)
    draw.line((76, 343, 948, 343), fill='#2c2e38', width=2)
    text('PROFIT PER HOUR  \u00b7  SILVER', 76, 382, 872, 20, blue, True, 2)
    text(compact(amounts['net_per_hour']), 66, 463, 882, 212, blue, True)

    def tile(label, value, box):
        x, y, right, bottom = box
        draw.rounded_rectangle(box, radius=25, fill='#1b1e28')
        text(label, x+34, y+33, right-x-68, 17, muted, True, 1.3)
        text(value, x+34, y+76, right-x-60, 47, white, True)

    tile('TOTAL LOOT', compact(amounts['gross']), (76, 664, 356, 806))
    tile('TIME', duration(session['seconds']), (372, 664, 652, 806))
    tile('KILLS', f"{session['kills']:,}", (668, 664, 948, 806))
    tile('COMBAT DPS', compact(session['damage']['combatDps']), (76, 830, 500, 967))
    tile('TOTAL DPS', compact(session['damage']['timerDps']), (524, 830, 948, 967))
    output = BytesIO()
    image.save(output, format='PNG')
    return output.getvalue()
