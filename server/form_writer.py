"""양식(HWPX)에 맞춰 문서 쓰기 — 양식에 있는 문단을 복제해 들여쓰기·내어쓰기·글자 모양을 그대로 지킨다.

kordoc patch 는 있는 문단의 글자만 바꾸고 문단을 늘리거나 줄이지 못한다. 양식의 예시 줄 수와 쓸 내용의 줄 수는
다르므로, 줄마다 양식에서 같은 부호(□ ○ ㅇ - · ※ 1. 가. …)를 쓴 문단을 찾아 통째로 복제한다.
- 문단 모양(paraPr: 왼쪽 여백·내어쓰기·탭)과 글자 모양(charPr) 번호는 양식 것을 그대로 쓴다. 새 모양을 만들지 않는다.
- 부호 앞뒤의 공백·탭(「   ㅇ 」「      - 」)도 양식 문단에서 글자 그대로 복사한다(양식마다 들여쓰기를 공백으로 맞춘 곳이 많다).
- 부호 글자·라벨((공 모 명))·본문의 글자 모양이 다르면 그것도 따른다. **굵게** 는 같은 글꼴·크기의 굵은 모양이 양식에 있을 때만.
- 새 문단에는 줄나눔 정보(linesegarray)를 넣지 않는다 → 한글이 열 때 다시 계산한다. 바꾸지 않은 문단은 건드리지 않는다.
- 표·그림이 든 문단은 지우거나 옮기지 않는다(편집 범위에 넣으면 거절).
짧은 칸 값(이름·날짜·금액)은 kordoc fill 이 채운다(server/automation_tools.py 의 work_form_write).
"""
import copy
import io
import re
import zipfile

from lxml import etree

HP = 'http://www.hancom.co.kr/hwpml/2011/paragraph'
HH = 'http://www.hancom.co.kr/hwpml/2011/head'


def hp(name):
    return '{%s}%s' % (HP, name)


# 문단 안에서 글이 아닌 개체. 이런 것이 든 문단은 편집 범위에 넣지 못한다.
OBJECTS = {'tbl', 'pic', 'secPr', 'ctrl', 'rect', 'ellipse', 'arc', 'polygon', 'curve', 'line', 'connectLine', 'container',
           'textart', 'equation', 'ole', 'video', 'chart', 'compose', 'dutmal', 'btn', 'radioBtn', 'checkBtn', 'comboBox', 'edit', 'listBox'}
OBJECT_NAMES = {'tbl': '표', 'pic': '그림', 'secPr': '구역 설정', 'ctrl': '조판 부호', 'rect': '글상자', 'container': '묶음 개체', 'equation': '수식', 'chart': '차트'}

# 줄 앞 부호. 번호형은 같은 종류로 묶는다(1. 2. → 1. / 가. 나. → 가. / ① ② → ①).
SYMBOL = re.compile(
    r'^(?P<lead>[ \t　]*)(?P<sym>'
    r'[□■◆◇◎●○◦ㅇ▶▷►▸▪•∙·ㆍ※＊➢➤✓√☞]|\*(?!\*)'
    r'|[-–—−](?=[ \t　])'
    r'|[①-⑳]|[❶-❿]|[⑴-⒇]'
    r'|\(\d{1,2}\)|\d{1,2}[.)](?![ \t　]*\d{1,2}\.)(?=[ \t　])'
    r'|\([가나다라마바사아자차카타파하]\)(?=[ \t\u3000])|[가나다라마바사아자차카타파하][.)](?=[ \t　])'
    r'|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,3}\.?|[IVX]{1,4}\.(?=[ \t　])'
    r')(?P<gap>[ \t　]*)')
# 모양이 비슷해 서로 바꿔 쓰는 부호: 쓴 부호가 양식에 없으면 같은 무리의 양식 부호로 바꿔 그 문단을 따른다.
ALIKE = [set('ㅇ○◦●◎'), set('-–—−'), set('·ㆍ•∙▪'), set('□■◆◇'), set('*＊※'), set('▶▷►▸➢➤☞')]
LABEL = re.compile(r'^(\([^()\n]{1,24}\)|\[[^\[\]\n]{1,24}\]|【[^【】\n]{1,24}】)')
BOLD = re.compile(r'\*\*(.+?)\*\*')
# 「키워드 : 설명」 — 양식에서 키워드만 다른 글자 모양(보통 굵게)이면 라벨처럼 따른다.
KEYWORD = re.compile(r'^([^:：\n()]{1,30}?)(?=\s*[:：])')
# 양식의 작성 안내·예시로 보이는 글. 다 쓴 뒤 남아 있으면 알려 준다.
GUIDE = re.compile(r'작성\s*(요령|방법|예시)|기재\s*(하|요망)|입력\s*하|예\s*시\)|○○|ㅇㅇ|OOO|XXX|xxx|0{3,}원')


def symbol_class(sym):
    """같은 종류의 번호를 한 무리로: '2.'→'1.', '나.'→'가.', '③'→'①', 'Ⅲ'→'Ⅰ'."""
    if re.fullmatch(r'\d{1,2}[.)]', sym): return '1' + sym[-1]
    if re.fullmatch(r'\(\d{1,2}\)', sym): return '(1)'
    if re.fullmatch(r'[가나다라마바사아자차카타파하][.)]', sym): return '가' + sym[-1]
    if re.fullmatch(r'\([가나다라마바사아자차카타파하]\)', sym): return '(가)'
    if re.fullmatch(r'[①-⑳]', sym): return '①'
    if re.fullmatch(r'[❶-❿]', sym): return '❶'
    if re.fullmatch(r'[⑴-⒇]', sym): return '⑴'
    if re.fullmatch(r'[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,3}\.?', sym): return 'Ⅰ' + ('.' if sym.endswith('.') else '')
    if re.fullmatch(r'[IVX]{1,4}\.', sym): return 'I.'
    return sym


class FormError(ValueError):
    pass


class Para:
    """양식의 문단 하나. atoms: 글자 단위 (charPr, 글자 또는 탭 요소)."""

    def __init__(self, el, pid, cell):
        self.el, self.id, self.cell = el, pid, cell
        self.objects = []
        self.atoms = []
        for run in el.findall(hp('run')):
            cp = run.get('charPrIDRef')
            for ch in run:
                tag = etree.QName(ch).localname
                if tag == 't':
                    self._text(cp, ch)
                elif tag in OBJECTS:
                    self.objects.append(tag)
        self.text = ''.join(a[1] if isinstance(a[1], str) else '\t' for a in self.atoms)
        m = SYMBOL.match(self.text) if self.text.strip() else None
        self.sym = symbol_class(m['sym']) if m else ''
        self.raw_sym = m['sym'] if m else ''
        self.prefix = m.end() if m else len(self.text) - len(self.text.lstrip(' \t　'))
        self.sym_at = (len(m['lead']), len(m['lead']) + len(m['sym'])) if m else (self.prefix, self.prefix)
        body = self.text[self.prefix:]
        self.label, self.label_kind = LABEL.match(body), 'paren'
        if not self.label:
            k = KEYWORD.match(body)
            # 키워드 부분과 나머지의 글자 모양이 다를 때만 라벨로 본다 (그냥 「구분 : 설명」 글이면 아니다)
            if k and self.char_of(self.prefix, self.prefix + k.end()) != self.char_of(self.prefix + k.end(), len(self.atoms)):
                self.label, self.label_kind = k, 'keyword'
        if not self.label: self.label_kind = ''

    def _text(self, cp, t):
        if t.text: self.atoms += [(cp, c) for c in t.text]
        for ch in t:
            tag = etree.QName(ch).localname
            if tag == 'tab': self.atoms.append((cp, ch))
            elif tag in ('lineBreak',): self.atoms.append((cp, '\n'))
            elif tag in ('nbSpace', 'fwSpace'): self.atoms.append((cp, ' '))
            if ch.tail: self.atoms += [(cp, c) for c in ch.tail]

    @property
    def container(self):
        return self.el.getparent()

    def char_of(self, start, end):
        """글자 범위에서 가장 많이 쓴 charPr."""
        count = {}
        for cp, ch in self.atoms[start:end]:
            if isinstance(ch, str) and ch.strip(): count[cp] = count.get(cp, 0) + 1
        return max(count, key=count.get) if count else (self.atoms[start][0] if start < len(self.atoms) else self._first_cp())

    def _first_cp(self):
        run = self.el.find(hp('run'))
        return run.get('charPrIDRef') if run is not None else '0'

    def style(self):
        """복제에 쓰는 모양: 앞부분(공백·부호) 글자들, 라벨·본문 charPr."""
        n = len(self.atoms)
        label_end = self.prefix + (self.label.end() if self.label else 0)
        body_cp = self.char_of(label_end, n) if label_end < n else self.char_of(self.prefix, n)
        label_cp = self.char_of(self.prefix, label_end) if self.label else None
        a, b = self.sym_at
        return {'lead': self.atoms[:a], 'sym': self.atoms[a:b], 'gap': self.atoms[b:self.prefix],
                'label_cp': label_cp if label_cp != body_cp else None, 'body_cp': body_cp}


class Form:
    def __init__(self, data):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise FormError('한글 양식(.hwpx) 파일이 아니에요. .hwp 양식은 한글에서 「다른 이름으로 저장 → HWPX」로 바꿔 올려 주세요.') from None
        names = self.zip.namelist()
        self.sections = sorted((n for n in names if re.fullmatch(r'Contents/section\d+\.xml', n)), key=lambda n: int(re.findall(r'\d+', n)[-1]))
        if 'Contents/header.xml' not in names or not self.sections:
            raise FormError('한글 양식(.hwpx) 구조가 아니에요.')
        parser = etree.XMLParser(remove_blank_text=False, resolve_entities=False, no_network=True, huge_tree=True)
        self.roots = {n: etree.fromstring(self.zip.read(n), parser) for n in self.sections}
        self.head = etree.fromstring(self.zip.read('Contents/header.xml'), parser)
        self._chars()
        self._index()
        self.next_id = 1900000000

    def _index(self):
        self.paras, self.tables = [], []
        for n in self.sections:
            self._walk(self.roots[n])
        self.by_id = {p.id: p for p in self.paras}

    def _chars(self):
        """charPr 번호 → (글꼴 묶음, 크기, 색, 굵게). 굵은 짝 찾기에 쓴다."""
        self.charinfo = {}
        for c in self.head.iter('{%s}charPr' % HH):
            font = c.find('{%s}fontRef' % HH)
            key = (tuple(sorted(font.attrib.items())) if font is not None else (), c.get('height'), c.get('textColor'),
                   c.find('{%s}italic' % HH) is not None, c.find('{%s}underline' % HH).get('type') if c.find('{%s}underline' % HH) is not None else None)
            self.charinfo[c.get('id')] = (key, c.find('{%s}bold' % HH) is not None)

    def bold_twin(self, cp):
        key, bold = self.charinfo.get(cp, (None, False))
        if bold or key is None: return cp
        return next((i for i, (k, b) in self.charinfo.items() if k == key and b), None)

    def _walk(self, root):
        for el in root.iter(hp('p')):
            cell = None
            tc = next((a for a in el.iterancestors() if a.tag == hp('tc')), None)
            if tc is not None:
                tbl = next(a for a in tc.iterancestors() if a.tag == hp('tbl'))
                if tbl not in self.tables: self.tables.append(tbl)
                addr = tc.find(hp('cellAddr'))
                cell = (self.tables.index(tbl) + 1, int(addr.get('rowAddr')) + 1, int(addr.get('colAddr')) + 1) if addr is not None else (self.tables.index(tbl) + 1, 0, 0)
            self.paras.append(Para(el, f'p{len(self.paras) + 1}', cell))
            if 'tbl' in self.paras[-1].objects:
                for t in el.iter(hp('tbl')):
                    if t not in self.tables: self.tables.append(t)

    # ---------------- 보기 ----------------
    def catalog(self):
        """부호마다 양식에서 처음 나온 문단 (본문·표 칸 따로)."""
        seen = {}
        for p in self.paras:
            if p.objects or not p.text.strip(): continue
            where = '표 칸' if p.cell else '본문'
            seen.setdefault((where, p.sym, p.label_kind if p.style()['label_cp'] else ''), p)
        return seen

    def outline(self, limit=110):
        lines = []
        for (where, sym, kind), p in self.catalog().items():
            st = p.style()
            size = lambda cp: '%gpt' % (int(self._height(cp)) / 100) if self._height(cp) else ''
            bold = lambda cp: ' 굵게' if self.charinfo.get(cp, (0, 0))[1] else ''
            shape = '「키워드 : 설명」의 키워드' if kind == 'keyword' else f'라벨 {p.label[0]}' if kind else ''
            label = f", {shape} {size(st['label_cp'])}{bold(st['label_cp'])}" if st['label_cp'] else ''
            lines.append(f"- {where} 「{p.raw_sym or '부호 없음'}」 [{p.id}] {size(st['body_cp'])}{bold(st['body_cp'])}{label} · 예) {p.text.strip()[:60]}")
        out = ['줄 앞 부호 → 그대로 복제할 양식 문단 (이 부호만 쓰세요. 들여쓰기는 공백이 아니라 부호로 나타내요)', *lines, '', '양식 문단 (번호는 work_form_write의 from·to에 씀)']
        # 표는 행마다 한 줄: 「  표3 2행 │ p85 계 │ p86 (빈 칸) │ …」. 칸 안 문단이 여럿이면 줄을 바꿔 같은 칸에 들여 쓴다.
        row, cell = None, None
        for p in self.paras:
            text = p.text.strip()
            shown = f"{p.id} {text[:limit]}{' …' if len(text) > limit else ''}" if text else f'{p.id} (빈 칸)'
            if p.objects:
                kinds = '·'.join(dict.fromkeys(OBJECT_NAMES.get(o, o) for o in p.objects))
                shown = f"{p.id} [{kinds} — 편집 범위에 넣지 못함]{' ' + text[:limit] if text else ''}"
            if p.cell:
                key = p.cell[:2]
                if key != row:
                    out.append(f"  표{p.cell[0]} {p.cell[1]}행 │ {shown}")
                elif p.cell != cell:
                    out[-1] += f' │ {shown}'
                else:
                    out[-1] += f' / {shown}'
                row, cell = key, p.cell
                continue
            row = cell = None
            if text or p.objects:
                out.append(shown)
        return '\n'.join(out)

    def _height(self, cp):
        for c in self.head.iter('{%s}charPr' % HH):
            if c.get('id') == cp: return c.get('height')
        return None

    def leftovers(self):
        """다 쓴 뒤에도 남은 작성 안내·예시 문단."""
        return [f'{p.id} {p.text.strip()[:60]}' for p in self.paras if not p.objects and GUIDE.search(p.text)]

    # ---------------- 쓰기 ----------------
    def _proto(self, line_sym, raw, scope, container_cell, kind=''):
        """줄의 부호에 맞는 양식 문단: 편집 범위 안 → 같은 칸·본문 → 문서 전체. 부호가 양식에 없으면 비슷한 부호로.
        kind: 줄의 라벨 모양('paren' (라벨) · 'keyword' 키워드 : · '') — 같은 모양의 양식 문단을 먼저 고른다."""
        def pick(sym):
            if not sym:   # 부호 없는 줄: 바꾸는 그 자리의 문단 모양이 먼저다(빈 칸이어도 그 칸의 정렬·글자 모양을 따른다)
                plain = [p for p in scope if not p.sym and not p.objects]
                if plain: return next((p for p in plain if p.text.strip()), plain[0])
            for group in (scope, [p for p in self.originals if bool(p.cell) == bool(container_cell)], self.originals):
                hit = [p for p in group if p.sym == sym and not p.objects and p.text.strip()]
                if hit: return next((p for p in hit if p.label_kind == kind), None) or next((p for p in hit if not p.label_kind), hit[0])
            return None
        found = pick(line_sym)
        if found or not raw: return found
        for group in ALIKE:
            if raw in group:
                for p in [*scope, *self.originals]:
                    if p.raw_sym in group and not p.objects and p.text.strip(): return p
        return None

    def _new(self, proto, text, raw='', page_break=False):
        """proto 문단을 복제해 text 를 넣는다. 번호 부호(1. 가. ① …)는 쓴 번호로, 나머지 부호는 양식 글자 그대로."""
        st = self.styles[proto.id]
        p = etree.Element(hp('p'), attrib=dict(proto.el.attrib), nsmap=proto.el.nsmap)
        self.next_id += 1
        p.set('id', str(self.next_id))
        p.set('pageBreak', '1' if page_break else '0')
        if 'columnBreak' in p.attrib: p.set('columnBreak', '0')
        sym = st['sym']
        if raw and raw != proto.raw_sym and symbol_class(raw) == proto.sym and proto.sym != raw:   # 같은 무리의 다른 번호
            cp = sym[0][0] if sym else st['body_cp']
            sym = [(cp, c) for c in raw]
        pieces = [*st['lead'], *sym, *st['gap']]
        body = text
        if st['label_cp']:
            m = (KEYWORD if proto.label_kind == 'keyword' else LABEL).match(body.replace('**', '') if body.startswith('**') else body)
            if m:
                body = body.replace('**', '', 2) if body.startswith('**') else body   # 「**키워드** : 설명」도 같은 라벨
                pieces += [(st['label_cp'], c) for c in m[1]]
                body = body[m.end():]
        pos = 0
        for m in BOLD.finditer(body):
            pieces += [(st['body_cp'], c) for c in body[pos:m.start()]]
            pieces += [(self.bold_twin(st['body_cp']) or st['body_cp'], c) for c in m[1]]
            pos = m.end()
        pieces += [(st['body_cp'], c) for c in body[pos:]]
        if not pieces: pieces = [(st['body_cp'], '')]
        run, t = None, None
        for cp, ch in pieces:
            if run is None or run.get('charPrIDRef') != cp:
                run = etree.SubElement(p, hp('run'), charPrIDRef=cp)
                t = etree.SubElement(run, hp('t'))
            if isinstance(ch, str):
                last = t[-1] if len(t) else None
                if last is None: t.text = (t.text or '') + ch
                else: last.tail = (last.tail or '') + ch
            else:
                t.append(copy.deepcopy(ch))
        return p

    def _line(self, line):
        """쓴 줄 → (부호 무리, 쓴 부호, 부호 뒤 글). 줄 앞 공백은 무시한다(들여쓰기는 양식 문단이 정한다)."""
        s = line.rstrip()
        m = SYMBOL.match(s) if s.strip() else None
        if not m: return '', '', s.strip()
        return symbol_class(m['sym']), m['sym'], s[m.end():]

    def write(self, edits):
        if not isinstance(edits, list) or not edits:
            raise FormError('edits에 바꿀 곳을 하나 이상 넣어 주세요.')
        self.originals = list(self.paras)
        self.styles = {p.id: p.style() for p in self.paras if not p.objects}
        plans, used = [], set()
        for i, e in enumerate(edits, 1):
            if not isinstance(e, dict) or not isinstance(e.get('lines'), list) or not all(isinstance(x, str) for x in e['lines']):
                raise FormError(f'{i}번째 편집: from(문단 번호)과 lines(줄 목록)가 필요해요.')
            a, b = self.by_id.get(e.get('from')), self.by_id.get(e.get('to') or e.get('from'))
            if a is None or b is None:
                raise FormError(f"{i}번째 편집: 없는 문단 번호예요({e.get('from')}~{e.get('to')}). work_form_outline의 번호를 쓰세요.")
            ia, ib = self.paras.index(a), self.paras.index(b)
            if ia > ib: raise FormError(f'{i}번째 편집: from이 to보다 뒤에 있어요.')
            span = self.paras[ia:ib + 1]
            if any(p.container is not a.container for p in span):
                raise FormError(f'{i}번째 편집({a.id}~{b.id}): 한 범위는 같은 칸(또는 본문) 안이어야 해요. 표 칸마다 나눠 주세요.')
            span = [p for p in span if p.el.getparent() is a.container]
            blocked = [p.id for p in span if p.objects]
            if blocked:
                raise FormError(f'{i}번째 편집: {", ".join(blocked)} 문단에는 표·그림 같은 개체가 있어 지우거나 바꿀 수 없어요. 그 앞뒤로 범위를 나눠 주세요.')
            if used & {p.id for p in span}:
                raise FormError(f'{i}번째 편집: 다른 편집과 범위가 겹쳐요.')
            used |= {p.id for p in span}
            plans.append((a, span, e['lines']))
        report = []
        for a, span, lines in plans:
            parent = a.container
            at = parent.index(span[0].el)
            page_break = span[0].el.get('pageBreak') == '1'
            made, missing = [], []
            for n, line in enumerate(lines):
                sym, raw, text = self._line(line)
                plain = text.replace('**', '')
                kind = 'paren' if LABEL.match(plain) else 'keyword' if KEYWORD.match(plain) else ''
                proto = self._proto(sym, raw, span, a.cell, kind)
                if proto is None:
                    proto = self._proto('', '', span, a.cell) or span[0]
                    if sym: missing.append(raw); text = line.strip()   # 양식에 없는 부호는 글자로 남긴다
                made.append(self._new(proto, text, raw, page_break and n == 0))
            for p in span: parent.remove(p.el)
            if not made and not len(parent.findall(hp('p'))):   # 칸이 비면 한글이 열지 못한다 — 빈 문단 하나는 남긴다
                made = [self._new(span[0], '')]
            for k, el in enumerate(made): parent.insert(at + k, el)
            report.append({'from': span[0].id, 'to': span[-1].id, 'lines': len(made), **({'unknown_symbols': sorted(set(missing))} if missing else {})})
        self._index()   # 번호가 바뀌었다: 남은 안내 문구 찾기 등은 새 문단으로
        return report

    def save(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as z:
            for info in self.zip.infolist():
                data = self.zip.read(info.filename)
                if info.filename in self.roots:
                    data = etree.tostring(self.roots[info.filename], xml_declaration=True, encoding='UTF-8', standalone=True)
                z.writestr(info, data, compress_type=info.compress_type)
        return out.getvalue()
