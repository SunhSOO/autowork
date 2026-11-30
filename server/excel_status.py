"""통합 현황 보고의 엑셀 시트 3개 (PDF와 같은 내용·색): 통합 현황, 프로젝트별 현황, 참여 일정."""
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from .excel_cards import setup, paper, FN
from .excel_style import visual_width, line_count
from .status_report import (NAVY, TEXT, GRAY, MUTED, LINE, ZEBRA, SHADE, GROUP, GREEN, AMBER, BLUE, RED, WHITE,
                            COUNT_COLORS, COUNT_LABELS, DAY_COLORS, alert)

GRID = Border(*[Side(style='thin', color=LINE)] * 4)


def put(ws, row, col, value=None, size=10, color=TEXT, bold=False, fill=None, align='center', grid=True, wrap=True):
    cell = ws.cell(row, col)
    if value is not None:
        cell.value = value
        if isinstance(value, str): cell.data_type = 's'      # '='로 시작하는 제목도 글자로 둔다
    cell.font = Font(name=FN, size=size, bold=bold, color=color)
    cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=wrap, indent=1 if align == 'left' and grid else 0)
    if fill: cell.fill = PatternFill('solid', fgColor=fill)
    if grid: cell.border = GRID
    return cell


def line(ws, row, c0, c1, text, size=10, color=GRAY, bold=False, height=20, wrap=False):
    ws.row_dimensions[row].height = height
    put(ws, row, c0, text, size, color, bold, align='left', grid=False, wrap=wrap)
    ws.merge_cells(start_row=row, end_row=row, start_column=c0, end_column=c1)
    return row + 1


def start(ws, widths, title, subtitle):
    c0, last = setup(ws, widths); c1 = c0 + len(widths) - 1
    row = line(ws, 3, c0, c1, title, 20, NAVY, True, 38)
    row = line(ws, row, c0, c1, subtitle, 10, GRAY, height=22)
    ws.row_dimensions[row].height = 10
    return c0, c1, last, row + 1


def header(ws, row, c0, labels, height=28):
    ws.row_dimensions[row].height = height
    for i, label in enumerate(labels):
        put(ws, row, c0 + i, label, 10, WHITE, True, NAVY, 'left' if i == 0 else 'center')
    ws.freeze_panes = ws.cell(row + 1, 1)
    return row + 1


def counts(ws, row, col, values, fill):
    for i in range(5):
        put(ws, row, col + i, '—' if values is None else str(values[i]), 10, COUNT_COLORS[i], fill=fill)


def people_sheet(ws, m):
    scope = f"    범위 {m['scope']}" if m['scope'] else ''
    c0, c1, last, row = start(ws, [12, 44, 12, 7, 7, 7, 7, 7, 46, 13, 13], '주간보고 통합 현황',
                              f"보고기간 {m['period']}    다음 주 계획 {m['next_period']}    원본 제출 시각 기준{scope}")
    spans = [(c0, c0 + 1), (c0 + 2, c0 + 7), (c0 + 8, c0 + 8), (c0 + 9, c0 + 10)]
    ws.row_dimensions[row].height = 30; ws.row_dimensions[row + 1].height = 20
    for (a, b), (value, label, red) in zip(spans, m['kpis']):
        put(ws, row, a, value, 16, RED if red else NAVY, True, align='left', grid=False, wrap=False)
        put(ws, row + 1, a, label, 10, GRAY, align='left', grid=False, wrap=False)
        for r in (row, row + 1): ws.merge_cells(start_row=r, end_row=r, start_column=a, end_column=b)
    ws.row_dimensions[row + 2].height = 10
    row = header(ws, row + 3, c0, ['구성원', '담당 프로젝트', '제출 / 대상', *COUNT_LABELS, '핵심 요약', '금주 기록', '차주 계획'])
    for n, p in enumerate(m['people']):
        fill = ZEBRA if n % 2 else WHITE; none = p['counts'] is None
        ws.row_dimensions[row].height = 50
        put(ws, row, c0, f"{p['name']}\n{p['team']}", fill=fill, align='left')
        put(ws, row, c0 + 1, ', '.join(p['projects']), fill=fill)
        put(ws, row, c0 + 2, f"{p['submitted']}/{p['total']}" + (f"\n작성 중 {p['drafting']}" if p['drafting'] else ''), fill=fill)
        counts(ws, row, c0 + 3, p['counts'], fill)
        put(ws, row, c0 + 8, '미제출 · 업무 확인 필요' if none else '\n'.join(a + b for a, b in p['summary']), color=MUTED if none else TEXT, fill=fill)
        put(ws, row, c0 + 9, '확인 필요' if none else p['this'], fill=fill)
        put(ws, row, c0 + 10, '확인 필요' if none else p['next'], fill=fill)
        row += 1
    if not m['people']: row = line(ws, row, c0, c1, '해당 주차의 보고 대상자가 없습니다.')
    ws.row_dimensions[row].height = 8
    row = line(ws, row + 1, c0, c1, m['people_note'])
    paper(ws, last, row - 1)


def project_sheet(ws, m):
    c0, c1, last, row = start(ws, [44, 13, 9, 9, 9, 9, 9, 78], '프로젝트별 제출·업무 현황',
                              f"{len(m['projects'])}개 프로젝트를 같은 기준으로 비교    상태별 건수는 제출된 보고만 집계")
    row = header(ws, row, c0, ['프로젝트', '제출 / 대상', *COUNT_LABELS, '주요 내용·확인사항'])
    for n, p in enumerate(m['projects']):
        fill = ZEBRA if n % 2 else WHITE; none = p['counts'] is None
        ws.row_dimensions[row].height = 30
        put(ws, row, c0, p['name'], 11, fill=fill, align='left')
        put(ws, row, c0 + 1, f"{p['submitted']}/{p['total']}", fill=fill)
        counts(ws, row, c0 + 2, p['counts'], fill)
        put(ws, row, c0 + 7, '미제출 · 업무 현황 확인 필요' if none else ' / '.join(p['note']), fill=fill)
        row += 1
    if not m['projects']: row = line(ws, row, c0, c1, '해당 주차의 보고 대상 프로젝트가 없습니다.')
    ws.row_dimensions[row].height = 8
    row = line(ws, row + 1, c0, c1, m['project_note'])
    paper(ws, last, row - 1)


def schedule_sheet(ws, m):
    days = m['days']
    c0, c1, last, row = start(ws, [28, 12, 10, 13, 13] + [6] * 14, '프로젝트별 참여 일정',
                              f"직원 1명당 한 행    금주 수행일과 차주 계획일 비교    보고기간 {m['period']}")
    ws.row_dimensions[row].height = 22
    for col, label, color in [(c0, '금주 수행', GREEN), (c0 + 1, '진행 업무 포함일', AMBER), (c0 + 3, '차주 계획', BLUE)]:
        put(ws, row, col, label, 11, color, True, align='left', grid=False, wrap=False)
    for col, label, color in [(c0 + 5, f"이번 주 {m['period'][5:]}", GREEN), (c0 + 12, f"다음 주 {m['next_period']}", BLUE)]:
        put(ws, row, col, label, 10, color, True, grid=False, wrap=False)
        ws.merge_cells(start_row=row, end_row=row, start_column=col, end_column=col + 6)
    row = header(ws, row + 1, c0, ['프로젝트', '참여 직원', '제출', '금주 일/건', '차주 일/건'] + [str(day.day) for day in days])
    n = 0
    for g in m['schedule']:
        first = row
        for person in g['rows']:
            fill = ZEBRA if n % 2 else WHITE; on = person['submitted']; color = TEXT if on else MUTED
            ws.row_dimensions[row].height = 36 if len(g['rows']) == 1 and visual_width(g['name']) > 26 else 24
            put(ws, row, c0, g['name'] if row == first else None, 11, NAVY, True, GROUP, 'left')
            labels = [person['name'], '완료' if on else '미제출'] + ([f"{person[k][0]}일 / {person[k][1]}건" for k in ('this', 'next')] if on else ['미확인'] * 2)
            for i, label in enumerate(labels): put(ws, row, c0 + 1 + i, label, color=color, fill=fill)
            for i, (day, state) in enumerate(zip(days, person['cells'])):
                if state: put(ws, row, c0 + 5 + i, '●', 8, WHITE, fill=DAY_COLORS[state])
                else: put(ws, row, c0 + 5 + i, None if on else '—', color=MUTED, fill=SHADE if day.weekday() >= 5 else fill)
            row += 1; n += 1
        if row - first > 1: ws.merge_cells(start_row=first, end_row=row - 1, start_column=c0, end_column=c0)
    if not m['schedule']: row = line(ws, row, c0, c1, '제출된 보고가 없어 표시할 일정이 없습니다.')
    ws.row_dimensions[row].height = 8; row += 1
    for note in m['schedule_notes'] + ['미제출은 일정·업무량 미확인']: row = line(ws, row, c0, c1, note)
    warning = alert(m['schedule'])
    if warning: row = line(ws, row, c0, c1, warning, 10, RED, height=18 * line_count(warning, 150), wrap=True)
    paper(ws, last, row - 1)


def status_sheets(wb, model):
    """통합 현황 3개 시트를 통합 보고 맨 앞에 넣는다."""
    for name, build in [('통합 현황', people_sheet), ('프로젝트별 현황', project_sheet), ('참여 일정', schedule_sheet)]:
        ws = wb.create_sheet(name); build(ws, model); ws.sheet_properties.tabColor = NAVY
