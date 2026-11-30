"""통합 현황 보고의 내용: 구성원별·프로젝트별 제출 현황과 참여 일정.

PDF(status_pdf)와 엑셀(excel_status)이 같은 값을 쓰도록 계산만 한다.
"""
import re
from datetime import date, timedelta
from .excel_cards import rank_key

NAVY, TEXT, GRAY, MUTED, LINE, ZEBRA, SHADE, GROUP = '172B45', '1B2A41', '5B6675', '9AA3AF', 'D7DEE8', 'F4F6FA', 'ECEFF4', 'E8EEF7'
GREEN, AMBER, BLUE, PURPLE, RED, WHITE = '16876F', 'C17A00', '3A5FC6', '6F52A8', 'C24848', 'FFFFFF'
COUNT_COLORS = [GREEN, AMBER, BLUE, PURPLE, RED]          # 완료·진행·계획·기타·이슈
COUNT_LABELS = ['완료', '진행', '계획', '기타', '이슈']
DAY_COLORS = {'done': GREEN, 'progress': AMBER, 'next': BLUE}
DRAFTING = {'draft', 'changes'}
GENERIC = re.compile(r'\d{4}|지능형|프로젝트형|시스템|개발|용역|사업|개발사업|제작')


def display_name(name):
    return '공통 업무' if name.strip() == '[기타]' else ' '.join(name.split())


def compact_name(name):
    """좁은 칸에 여러 프로젝트를 나열할 때 쓰는 짧은 이름 (괄호와 '용역·사업' 같은 일반어를 뺀다)."""
    full = display_name(name)
    words = [w for w in re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', full).split() if not GENERIC.fullmatch(w)]
    return ' '.join(words) or full


def days_of(items, first, last):
    """(범위 안의 날짜 집합, 그 범위에 날짜가 있는 업무 건수). 날짜가 없는 업무는 일정에 넣지 않는다."""
    found, count = set(), 0
    for item in items:
        hit = set()
        for value in item.get('dates') or []:
            try: day = date.fromisoformat(value)
            except (TypeError, ValueError): continue
            if first <= day <= last: hit.add(day)
        found |= hit; count += bool(hit)
    return found, count


def span(days):
    if not days: return '—'
    a, b = min(days), max(days)
    if a == b: return f'{a.month}/{a.day}'
    return f'{a.month}/{a.day}–{b.day}' if a.month == b.month else f'{a.month}/{a.day}–{b.month}/{b.day}'


def lead(titles, prefix=''):
    """(첫 제목, ' 외 N건'): 좁은 칸에서는 제목만 줄이고 건수는 남긴다."""
    if not titles: return None
    return (prefix + ' '.join(titles[0].split()), f' 외 {len(titles)-1}건' if len(titles) > 1 else '')


def status_model(data):
    start = date.fromisoformat(data['week'])
    days = [start + timedelta(i) for i in range(14)]
    this, following = (days[0], days[6]), (days[7], days[13])
    reports = {(r['user_id'], r['project_id']): r for r in data['reports']}
    entries = []
    for target in data['targets']:
        if not target.get('visible', True): continue
        report = reports.get((target['user_id'], target['project_id']))
        sections = ([s['items'] for s in report['sections']] + [[]] * 5)[:5] if report else None
        entries.append({**target, 'sections': sections})

    def totals(group):
        done = [e for e in group if e['sections']]
        return [sum(len(e['sections'][i]) for e in done) for i in range(5)] if done else None

    def titles(group, index):
        return [item['title'] for e in group if e['sections'] for item in e['sections'][index]]

    by_person, by_project = {}, {}
    for e in entries:
        by_person.setdefault(e['user_id'], []).append(e)
        by_project.setdefault(e['project_id'], []).append(e)

    people = []
    for uid, group in by_person.items():
        done = [e for e in group if e['sections']]
        who = (done or group)[0]
        work = [item for e in done for item in e['sections'][0] + e['sections'][1]]
        plans = [item for e in done for item in e['sections'][2]]
        issues = titles(group, 4)
        people.append({
            'user_id': uid, 'name': who['name'], 'team': who.get('team') or '', 'rank': who.get('rank') or '', 'role': who.get('position') or '',
            'projects': [compact_name(e['project_name']) for e in group],
            'submitted': len(done), 'total': len(group), 'drafting': sum(e['state'] in DRAFTING for e in group),
            'counts': totals(group),
            'summary': [x for x in [lead([i['title'] for i in work]) or ('금주 업무 기록 없음', ''),
                                    lead(issues, '이슈 ') or lead([i['title'] for i in plans], '차주 ')] if x] if done else [],
            'this': span(days_of(work, *this)[0]) if done else None,
            'next': span(days_of(plans, *following)[0]) if done else None})
    people.sort(key=lambda p: (0 if p['submitted'] == p['total'] else 1 if p['submitted'] else 2, *rank_key(p), p['user_id']))
    order = {p['user_id']: i for i, p in enumerate(people)}

    projects, schedule = [], []
    for pid, group in by_project.items():
        done = [e for e in group if e['sections']]
        name = display_name(group[0]['project_name'])
        issues, plans = titles(group, 4), titles(group, 2)
        note = [' '.join(x.split()) for x in [(issues or titles(group, 0) or titles(group, 1) or [''])[0], '차주 ' + plans[0] if plans else ''] if x]
        projects.append({'project_id': pid, 'name': name, 'submitted': len(done), 'total': len(group), 'counts': totals(group),
                         'note': (note or ['제출 내용 없음']) if done else []})
        if not done: continue
        rows = []
        for e in sorted(group, key=lambda e: order[e['user_id']]):
            row = {'name': e['name'], 'submitted': bool(e['sections']), 'cells': [None] * 14}
            if e['sections']:
                work, (ahead, ahead_count) = days_of(e['sections'][0], *this), days_of(e['sections'][2], *following)
                moving = days_of(e['sections'][1], *this)
                row.update(this=(len(work[0] | moving[0]), work[1] + moving[1]), next=(len(ahead), ahead_count))
                row['cells'] = ['progress' if d in moving[0] else 'done' if d in work[0] else 'next' if d in ahead else None for d in days]
            rows.append(row)
        schedule.append({'name': name, 'rows': rows, 'issues': issues})
    projects.sort(key=lambda p: (not p['submitted'], p['name'], p['project_id']))
    schedule.sort(key=lambda g: g['name'])

    counts = totals(entries) or [0] * 5
    submitted = sum(bool(e['sections']) for e in entries)
    drafting = sum(e['state'] in DRAFTING for e in entries)
    partial = sum(1 for p in people if p['submitted'] < p['total'] and (p['submitted'] or p['drafting']))
    dot = lambda d: f'{d.month:02d}.{d.day:02d}'
    period = f'{start.year}.{dot(start)}–{dot(days[6])}'
    return {
        'week': data['week'], 'scope': data.get('team') or '', 'days': days, 'period': period, 'next_period': f'{dot(days[7])}–{dot(days[13])}',
        'footer': f'GAILAB / 주간보고 {period}',
        'kpis': [(f'{submitted} / {len(entries)}', '프로젝트별 보고 제출', False),
                 (f"{sum(p['submitted'] == p['total'] for p in people)} / {len(people)}명", '전 프로젝트 제출', False),
                 (f'{counts[0]} 완료 · {counts[1]} 진행', '이번 주 업무', False),
                 (f'{counts[2]} 계획 · {counts[4]} 이슈', '다음 주 계획·확인사항', True)],
        'people': people, 'projects': projects, 'schedule': schedule,
        'people_note': f'미제출 {len(entries)-submitted}건 = 작성 중 {drafting}건 + 미작성 {len(entries)-submitted-drafting}건  /  '
                       f'일부 제출·작성 중 {partial}명  /  날짜 없는 업무는 일정에서 제외',
        'project_note': '대상 건수는 구성원×프로젝트 기준입니다. ‘공통 업무’는 [기타] 프로젝트를 뜻합니다.',
        'schedule_notes': ['일수는 프로젝트·직원별 업무일의 중복을 제거한 값입니다. 같은 날 여러 프로젝트를 수행할 수 있습니다.',
                           '시간·공수·기여율을 뜻하지 않습니다. 0일은 해당 주의 날짜 기록 없음, 미확인은 해당 프로젝트 보고 미제출입니다.']}


def alert(groups):
    """참여 일정 아래 빨간 확인사항 줄: 그 쪽에 나온 프로젝트의 이슈 제목."""
    parts = [f"{g['name']} {' · '.join(g['issues'][:2])}" for g in groups if g['issues']]
    return '확인사항  ' + '.  '.join(parts) if parts else ''
