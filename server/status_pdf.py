"""통합 현황 보고를 16:9 PDF로 그린다 (통합 현황 · 프로젝트별 현황 · 참여 일정)."""
import io
import os
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from .status_report import (NAVY, TEXT, GRAY, MUTED, LINE, ZEBRA, SHADE, GROUP, GREEN, AMBER, BLUE, RED, WHITE,
                            COUNT_COLORS, COUNT_LABELS, DAY_COLORS, alert, compact_name)

W, H, MX = 960, 540, 36
CW = W - 2 * MX
R, B = 'GailabStatus', 'GailabStatus-Bold'
# 한글 글꼴: Windows는 맑은 고딕, 서버 이미지는 나눔고딕(fonts-nanum). 다른 글꼴은 환경 변수로 지정한다.
FONT_FILES = [('C:/Windows/Fonts/malgun.ttf', 'C:/Windows/Fonts/malgunbd.ttf'),
              ('/usr/share/fonts/truetype/nanum/NanumGothic.ttf', '/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf')]


def fonts():
    if R in pdfmetrics.getRegisteredFontNames(): return
    custom = os.environ.get('WEEKNOTE_PDF_FONT')
    pairs = ([(custom, os.environ.get('WEEKNOTE_PDF_FONT_BOLD') or custom)] if custom else []) + FONT_FILES
    for regular, bold in pairs:
        if os.path.exists(regular) and os.path.exists(bold):
            pdfmetrics.registerFont(TTFont(R, regular)); pdfmetrics.registerFont(TTFont(B, bold)); return
    raise RuntimeError('PDF에 쓸 한글 글꼴을 찾을 수 없습니다.')


def width(text, size, bold=False): return pdfmetrics.stringWidth(text, B if bold else R, size)


def fit(text, room, size, bold=False):
    """한 줄에 들어가도록 뒤를 줄인다."""
    if width(text, size, bold) <= room: return text
    while text and width(text + '…', size, bold) > room: text = text[:-1]
    return text.rstrip() + '…'


def wrap(tokens, joiner, room, size, limit=3, bold=False, count=True):
    """항목을 구분자로 이어 붙이며 줄을 나눈다. 줄 수를 넘으면 '외 N'을 붙이거나(count) 마지막 줄을 줄인다."""
    lines, used = [''], 0
    for token in tokens:
        token = fit(token, room, size, bold)
        trial = lines[-1] + (joiner if lines[-1] else '') + token
        if lines[-1] and width(trial + joiner.rstrip(), size, bold) > room:
            if len(lines) == limit: break
            lines[-1] += joiner.rstrip(); lines.append(token)
        else: lines[-1] = trial
        used += 1
    if used < len(tokens):
        if count: lines[-1] = fit(lines[-1], room - width(f' 외 {len(tokens)-used}', size), size) + f' 외 {len(tokens)-used}'
        else: lines[-1] = fit(lines[-1] + joiner + joiner.join(tokens[used:]), room, size, bold)
    return lines


def joined(parts, room, size, sep=' / '):
    """여러 조각을 한 줄에 넣는다. 넘치면 조각마다 같은 폭을 주고 각각 줄인다."""
    text = sep.join(parts)
    if width(text, size) <= room or not parts: return text
    share = (room - width(sep, size) * (len(parts) - 1)) / len(parts)
    short = [p for p in parts if width(p, size) <= share]
    spare = (share * len(short) - sum(width(p, size) for p in short)) / max(1, len(parts) - len(short))
    return sep.join(p if p in short else fit(p, share + spare, size) for p in parts)


def headed(pair, room, size):
    """(제목, ' 외 N건')에서 제목만 줄여 건수는 남긴다."""
    return fit(pair[0], room - width(pair[1], size), size) + pair[1]


def chunks(items, limit, weight=lambda item: 1):
    """한 쪽에 들어가는 만큼씩 나눈다. 묶음 하나가 한 쪽보다 크면 그 묶음만 한 쪽을 쓴다."""
    pages, used = [[]], 0
    for item in items:
        if pages[-1] and used + weight(item) > limit: pages.append([]); used = 0
        pages[-1].append(item); used += weight(item)
    return pages


class Doc:
    def __init__(self, model):
        fonts()
        self.m = model; self.buf = io.BytesIO(); self.number = 0
        self.c = canvas.Canvas(self.buf, pagesize=(W, H))
        self.c.setTitle('지아이랩 주간보고 통합 현황'); self.c.setAuthor('지아이랩')

    def text(self, x, top, value, size=10.5, color=TEXT, bold=False, align='left'):
        self.c.setFont(B if bold else R, size); self.c.setFillColor(HexColor('#' + color))
        {'left': self.c.drawString, 'center': self.c.drawCentredString, 'right': self.c.drawRightString}[align](x, H - top, value)

    def box(self, x, top, w, h, fill=None):
        self.c.setStrokeColor(HexColor('#' + LINE)); self.c.setLineWidth(.5)
        if fill: self.c.setFillColor(HexColor('#' + fill))
        self.c.rect(x, H - top - h, w, h, stroke=1, fill=1 if fill else 0)

    def cell(self, x, top, w, h, lines=(), fill=None, color=TEXT, bold=False, size=10.5, align='center', dot=False):
        self.box(x, top, w, h, fill)
        if dot:
            self.c.setFillColor(HexColor('#' + WHITE)); self.c.circle(x + w / 2, H - top - h / 2, 1.9, stroke=0, fill=1)
        lines = [lines] if isinstance(lines, str) else list(lines)
        if lines == ['—']:      # 줄표는 글자 대신 선으로 그려 색이 또렷하게 보이게 한다
            self.c.setStrokeColor(HexColor('#' + color)); self.c.setLineWidth(.9)
            self.c.line(x + w / 2 - 5, H - top - h / 2, x + w / 2 + 5, H - top - h / 2); return
        step = size * 1.28; first = top + (h - step * len(lines)) / 2 + step / 2 + size * .36
        at = {'left': x + 6, 'center': x + w / 2, 'right': x + w - 6}[align]
        for i, line in enumerate(lines):
            self.text(at, first + i * step, fit(line, w - 8, size, bold), size, color, bold, align)

    def page(self, title, subtitle):
        if self.number: self.c.showPage()
        self.number += 1
        self.text(MX, 50, title, 26, NAVY, True)
        self.text(MX, 79, subtitle, 11.5, GRAY)
        self.text(MX, 524, self.m['footer'], 8.5, GRAY)
        self.text(W - MX, 524, f'{self.number:02d}', 8.5, GRAY, align='right')

    def header(self, top, h, cols):
        x = MX
        for label, w in cols:
            self.cell(x, top, w, h, label, NAVY, WHITE, True, 10.5, 'left' if x == MX else 'center'); x += w

    def save(self):
        self.c.save(); return self.buf.getvalue()


def scaled(widths): return [w * CW / sum(widths) for w in widths]


def numbered(title, index, total): return title if total == 1 else f'{title} {index+1}/{total}'


def people_pages(d):
    m = d.m
    widths = scaled([118, 344, 113, 54, 54, 54, 55, 55, 279, 110, 109])
    cols = list(zip(['구성원', '담당 프로젝트', '제출 / 대상', *COUNT_LABELS, '핵심 요약', '금주 기록', '차주 계획'], widths))
    rows = []
    for p in m['people']:
        lines = wrap(p['projects'], ', ', widths[1] - 10, 10)
        rows.append([p, lines, max(28, len(lines) * 12.8 + 2), max(34.3, len(lines) * 13 + 8)])   # 최소 높이, 넉넉한 높이
    scope = f"    범위 {m['scope']}" if m['scope'] else ''
    room = 486 - 166 - 34.3
    pages = chunks(rows, room, lambda row: row[2])
    for part in pages:      # 남는 높이를 행에 나눠 주되, 넉넉한 높이를 넘기지 않는다
        low, high = sum(r[2] for r in part), sum(r[3] for r in part)
        share = min(1, (room - low) / (high - low)) if high > low else 0
        for r in part: r[2] += (r[3] - r[2]) * max(0, share)
    for index, part in enumerate(pages):
        d.page(numbered('주간보고 통합 현황', index, len(pages)), f"보고기간 {m['period']}    다음 주 계획 {m['next_period']}    원본 제출 시각 기준{scope}")
        for i, (value, label, red) in enumerate(m['kpis']):
            d.text(MX + i * CW / 4, 121, value, 19, RED if red else NAVY, True)
            d.text(MX + i * CW / 4, 142, label, 10.5, GRAY)
        top = 166; d.header(top, 34.3, cols); top += 34.3
        for n, (p, lines, h, _) in enumerate(part):
            fill = ZEBRA if n % 2 else None; x = MX; none = p['counts'] is None
            cells = [dict(lines=[p['name'], p['team']], align='left'), dict(lines=lines, size=10),
                     dict(lines=[f"{p['submitted']}/{p['total']}"] + ([f"작성 중 {p['drafting']}"] if p['drafting'] else []))]
            cells += [dict(lines='—' if none else str(p['counts'][i]), color=COUNT_COLORS[i]) for i in range(5)]
            cells += [dict(lines=['미제출 · 업무 확인 필요'], color=MUTED) if none else dict(lines=[headed(s, widths[8] - 10, 10) for s in p['summary']], size=10),
                      dict(lines='확인 필요' if none else p['this']), dict(lines='확인 필요' if none else p['next'])]
            for w, cell in zip(widths, cells):
                d.cell(x, top, w, h, fill=fill, **cell); x += w
            top += h
        if not m['people']: d.text(MX, top + 22, '해당 주차의 보고 대상자가 없습니다.', color=GRAY)
        d.text(MX, 503, m['people_note'], 10.5, GRAY)


def project_pages(d):
    m = d.m
    widths = scaled([345, 127, 77, 77, 78, 77, 78, 486]); h = 25.5
    cols = list(zip(['프로젝트', '제출 / 대상', *COUNT_LABELS, '주요 내용·확인사항'], widths))
    pages = chunks(m['projects'], 13)
    for index, part in enumerate(pages):
        d.page(numbered('프로젝트별 제출·업무 현황', index, len(pages)), f"{len(m['projects'])}개 프로젝트를 같은 기준으로 비교    상태별 건수는 제출된 보고만 집계")
        top = 110; d.header(top, h, cols); top += h
        for n, p in enumerate(part):
            fill = ZEBRA if n % 2 else None; x = MX; none = p['counts'] is None
            cells = [dict(lines=p['name'], align='left', size=11), dict(lines=f"{p['submitted']}/{p['total']}")]
            cells += [dict(lines='—' if none else str(p['counts'][i]), color=COUNT_COLORS[i]) for i in range(5)]
            cells += [dict(lines='미제출 · 업무 현황 확인 필요' if none else joined(p['note'], widths[7] - 10, 10.5))]
            for w, cell in zip(widths, cells):
                d.cell(x, top, w, h, fill=fill, **cell); x += w
            top += h
        if not m['projects']: d.text(MX, top + 22, '해당 주차의 보고 대상 프로젝트가 없습니다.', color=GRAY)
        d.text(MX, 493, m['project_note'], 10.5, GRAY)


def schedule_pages(d):
    m = d.m; days = m['days']
    widths = scaled([163, 100, 82, 105, 104] + [56.5] * 14)
    cols = list(zip(['프로젝트', '참여 직원', '제출', '금주 일/건', '차주 일/건'] + [str(day.day) for day in days], widths))
    left = MX + sum(widths[:5]); day_w = widths[5]
    # 한 쪽에 13행. 프로젝트는 되도록 한 쪽에 모으고, 13행이 넘는 프로젝트만 나눈다.
    groups = [{**g, 'rows': g['rows'][i:i + 13]} for g in m['schedule'] for i in range(0, len(g['rows']), 13)]
    pages = chunks(groups, 13, lambda g: len(g['rows'])) if groups else [[]]
    for index, part in enumerate(pages):
        d.page(numbered('프로젝트별 참여 일정', index, len(pages)), f"직원 1명당 한 행    금주 수행일과 차주 계획일 비교    보고기간 {m['period']}")
        for x, label, color in [(MX, '금주 수행', GREEN), (MX + 96, '진행 업무 포함일', AMBER), (MX + 240, '차주 계획', BLUE)]:
            d.text(x, 105, label, 12, color, True)
        d.text(W - MX, 105, '미제출은 일정·업무량 미확인', 11.5, GRAY, align='right')
        d.text(left + day_w * 3.5, 127, f"이번 주 {m['period'][5:]}", 10.5, GREEN, True, 'center')
        d.text(left + day_w * 10.5, 127, f"다음 주 {m['next_period']}", 10.5, BLUE, True, 'center')
        top = 135; d.header(top, 34, cols); top += 34
        count = sum(len(g['rows']) for g in part)
        h = min(28.7, (445 - top) / max(count, 1)); n = 0
        for g in part:
            block = h * len(g['rows'])
            d.box(MX, top, widths[0], block, GROUP)
            size = 11.5 if block >= 30 else 10; step = size * 1.3; room = widths[0] - 12
            name = g['name'] if block >= 2 * step or width(g['name'], size, True) <= room else compact_name(g['name'])
            lines = wrap(name.split(), ' ', room, size, max(1, int(block // step)), True, False)
            for i, line in enumerate(lines):
                d.text(MX + 6, top + (block - step * len(lines)) / 2 + size + i * step, line, size, NAVY, True)
            for row in g['rows']:
                x = MX + widths[0]; fill = ZEBRA if n % 2 else None; on = row['submitted']; color = TEXT if on else MUTED
                labels = [row['name'], '완료' if on else '미제출'] + ([f"{row[k][0]}일 / {row[k][1]}건" for k in ('this', 'next')] if on else ['미확인'] * 2)
                for w, label in zip(widths[1:5], labels):
                    d.cell(x, top, w, h, label, fill, color); x += w
                for day, state in zip(days, row['cells']):
                    weekend = day.weekday() >= 5
                    if state: d.cell(x, top, day_w, h, fill=DAY_COLORS[state], dot=True)
                    else: d.cell(x, top, day_w, h, '' if on else '—', SHADE if weekend else fill, MUTED)
                    x += day_w
                top += h; n += 1
        if not groups: d.text(MX, top + 22, '제출된 보고가 없어 표시할 일정이 없습니다.', color=GRAY)
        for i, note in enumerate(m['schedule_notes']): d.text(MX, 458 + i * 17, note, 10.5, GRAY)
        d.text(MX, 499, fit(alert(part), CW, 11.5), 11.5, RED)


def status_pdf(model):
    d = Doc(model)
    people_pages(d); project_pages(d); schedule_pages(d)
    return d.save()
