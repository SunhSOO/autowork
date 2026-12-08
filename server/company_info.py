"""회사 기본정보(회사명·대표자·사업자등록번호·설립일·주소 등).

양식의 「수혜기업·신청기업」 칸처럼 회사 정보를 묻는 칸을 AI가 채울 때 근거로 쓴다(work_company_info).
관리자가 연결 설정 → 회사 정보에서 넣고, 대화로도 바꾼다(work_company_info_save, 미리보기 후 confirmed).
값이 비어 있는 칸은 추측하지 않고 비워 두게 한다.
"""
import time

from fastapi import Depends, HTTPException, Request

from .automation_tools import CONFIRMED, NOT_YET, tool
from .db import connection

# (키, 화면 이름). 순서가 화면·도구 결과 순서다.
FIELDS = [
    ('name', '회사명'), ('name_en', '영문 회사명'), ('ceo', '대표자'), ('biz_no', '사업자등록번호'), ('corp_no', '법인등록번호'),
    ('founded', '설립일'), ('type', '기업 형태'), ('biz_type', '업태'), ('biz_item', '종목'), ('industry_code', '업종 코드'),
    ('employees', '종업원 수'), ('products', '주생산품·주요 사업'), ('capital', '자본금'), ('revenue', '최근 매출액'),
    ('address', '본사 주소'), ('zip', '우편번호'), ('phone', '대표 전화'), ('fax', '팩스'), ('email', '대표 이메일'),
    ('homepage', '홈페이지'), ('ceo_phone', '대표자 휴대전화'), ('ceo_email', '대표자 이메일'),
]
LABEL = dict(FIELDS)
KEY_OF = {label: key for key, label in FIELDS}
MAX_VALUE = 300
MAX_EXTRA = 30
WHERE = '관리자가 일봄 「연결 설정 → 회사 정보」에서 넣을 수 있어요.'


def _table(c):
    c.execute('CREATE TABLE IF NOT EXISTS company_info(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL, updated_by INTEGER)')


def read(c):
    """{'values': {키: 값}, 'extra': [{'label','value'}], 'updated', 'updated_by'}"""
    _table(c)
    rows = {r['key']: r for r in c.execute('SELECT key,value,updated,updated_by FROM company_info')}
    values = {k: rows[k]['value'] for k, _ in FIELDS if k in rows}
    extra = []
    for k, r in sorted(rows.items(), key=lambda x: x[0]):
        if k.startswith('extra:'):
            extra.append({'label': k[6:], 'value': r['value']})
    last = max(rows.values(), key=lambda r: r['updated'] or 0) if rows else None
    who = None
    if last and last['updated_by']:
        u = c.execute('SELECT name FROM users WHERE id=?', (last['updated_by'],)).fetchone()
        who = u['name'] if u else None
    return {'values': values, 'extra': extra, 'updated': last['updated'] if last else None, 'updated_by': who}


def _clean(text, label):
    if text is None:
        return ''
    if not isinstance(text, str):
        raise HTTPException(422, f'{label} 값은 글자로 넣어 주세요.')
    text = ' '.join(text.split()) if label != '주생산품·주요 사업' else text.strip()
    if len(text) > MAX_VALUE:
        raise HTTPException(422, f'{label}은 {MAX_VALUE}자 이내로 넣어 주세요.')
    return text


def normalize(values=None, extra=None):
    """화면·도구가 보낸 값 → {키: 값}(빈 값은 지움 표시 '')와 추가 칸 목록. 키 대신 화면 이름(회사명 등)도 받는다."""
    out = {}
    for k, v in (values or {}).items():
        key = k if k in LABEL else KEY_OF.get(str(k).strip())
        if not key:
            raise HTTPException(422, f"'{k}'은 회사 정보 칸이 아니에요. 추가 칸(extra)으로 넣어 주세요. 칸: " + ', '.join(LABEL.values()))
        out[key] = _clean(v, LABEL[key])
    rows = None
    if extra is not None:
        if not isinstance(extra, list) or len(extra) > MAX_EXTRA:
            raise HTTPException(422, f'추가 칸은 {MAX_EXTRA}개까지 넣을 수 있어요.')
        rows = []
        for item in extra:
            label = _clean((item or {}).get('label'), '추가 칸 이름')[:40]
            value = _clean((item or {}).get('value'), label or '추가 칸')
            if label and value:
                rows.append({'label': label, 'value': value})
    return out, rows


def save(c, uid, values, extra=None):
    _table(c)
    t = time.time()
    for key, value in values.items():
        if value:
            c.execute('INSERT INTO company_info(key,value,updated,updated_by) VALUES(?,?,?,?) '
                      'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated,updated_by=excluded.updated_by', (key, value, t, uid))
        else:
            c.execute('DELETE FROM company_info WHERE key=?', (key,))
    if extra is not None:
        c.execute("DELETE FROM company_info WHERE key LIKE 'extra:%'")
        for item in extra:
            c.execute('INSERT OR REPLACE INTO company_info(key,value,updated,updated_by) VALUES(?,?,?,?)', ('extra:' + item['label'], item['value'], t, uid))
    c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)', (uid, 'company_info_save', ','.join(sorted(values)) or 'extra', t))


def view(c):
    data = read(c)
    return {'fields': [{'key': k, 'label': label, 'value': data['values'].get(k, '')} for k, label in FIELDS],
            'extra': data['extra'], 'updated': data['updated'], 'updated_by': data['updated_by']}


def mount_company_info(app, db_path):
    from .security import authenticate

    def db():
        with connection(db_path) as c:
            yield c

    def user(request: Request, c=Depends(db)):
        return authenticate(c, request)

    @app.get('/api/company-info')
    def get_info(u=Depends(user), c=Depends(db)):
        return view(c)

    @app.put('/api/company-info')
    def put_info(body: dict, u=Depends(user), c=Depends(db)):
        if u['role'] != 'admin':
            raise HTTPException(403, '회사 정보는 관리자만 바꿀 수 있어요.')
        values, extra = normalize(body.get('values') or {}, body.get('extra'))
        save(c, u['id'], values, extra)
        return {**view(c), 'message': '회사 정보를 저장했어요.'}


def _db(ctx):
    path = ctx.services.get('db_path')
    if not path:
        raise HTTPException(503, '회사 정보를 읽을 수 없어요.')
    return connection(path)


@tool('work_company_info', '회사 기본정보(회사명·대표자·사업자등록번호·법인등록번호·설립일·기업 형태·업태·종목·종업원 수·주생산품·주소·전화·이메일 등)를 봅니다. '
      '양식의 수혜기업·신청기업·회사 개요처럼 우리 회사 정보를 묻는 칸을 채울 때 먼저 부르고, 여기 있는 값만 씁니다. '
      'empty에 있는 칸은 추측하지 말고 비워 둔 뒤, 관리자가 「연결 설정 → 회사 정보」에서 넣으면 채울 수 있다고 알립니다.')
def company_info(ctx, a):
    with _db(ctx) as c:
        data = read(c)
    filled = {LABEL[k]: v for k, v in data['values'].items()}
    filled.update({x['label']: x['value'] for x in data['extra']})
    empty = [label for k, label in FIELDS if k not in data['values']]
    out = {'company': filled, 'empty': empty, 'where_to_fill': WHERE}
    if data['updated']:
        out['updated'] = time.strftime('%Y-%m-%d', time.localtime(data['updated'])) + (f" ({data['updated_by']})" if data['updated_by'] else '')
    if not filled:
        out['note'] = '아직 넣은 회사 정보가 없어요. ' + WHERE
    return out


@tool('work_company_info_save', '회사 기본정보를 넣거나 고칩니다(values: 칸 이름 → 값, 빈 값은 지움). 칸: ' + ', '.join(LABEL.values()) + '. '
      '목록에 없는 칸은 extra([{label,value}] — 넣으면 추가 칸 전체를 이 목록으로 바꿈)로 넣습니다. 먼저 confirmed 없이 불러 바뀔 내용을 보여 주고, 사용자가 저장하라고 답한 뒤 confirmed=true로 다시 부릅니다.',
      {'values': {'type': 'object', 'additionalProperties': {'type': 'string', 'maxLength': MAX_VALUE}, 'description': '예: {"대표자": "홍길동", "설립일": "2019-03-04"}'},
       'extra': {'type': 'array', 'maxItems': MAX_EXTRA, 'items': {'type': 'object', 'properties': {'label': {'type': 'string', 'maxLength': 40}, 'value': {'type': 'string', 'maxLength': MAX_VALUE}},
                                                                   'required': ['label', 'value'], 'additionalProperties': False}},
       'confirmed': CONFIRMED}, write=True, admin=True)
def company_info_save(ctx, a):
    values, extra = normalize(a.get('values') or {}, a.get('extra'))
    if not values and extra is None:
        raise HTTPException(422, '바꿀 값(values)이나 추가 칸(extra)을 넣어 주세요.')
    with _db(ctx) as c:
        before = read(c)
        changes = [{'칸': LABEL[k], '지금': before['values'].get(k, ''), '바꿀 값': v or '(지움)'} for k, v in values.items() if before['values'].get(k, '') != v]
        if extra is not None:
            changes.append({'칸': '추가 칸', '지금': before['extra'], '바꿀 값': extra})
        if not a.get('confirmed'):
            return {'status': 'needs_confirmation', 'message': NOT_YET, 'changes': changes}
        if not changes:
            return {'status': 'unchanged', 'message': '바뀌는 값이 없어요.'}
        save(c, ctx.user['id'], values, extra)
    return {'status': 'saved', 'message': '회사 정보를 저장했어요.', 'changes': changes}
