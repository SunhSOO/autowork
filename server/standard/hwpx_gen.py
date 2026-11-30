"""(kordoc scripts/표준용역/hwpx_gen.py 사본 — 원본을 고치면 여기에도 반영)
md 블록 → HWPX (지아이랩 양식 기준 서식).

서식 기준(output/양식_지아이랩 실측):
  본문 함초롬돋움 · 장평 95 · 자간 -5 · 줄간격 160%
  표   맑은 고딕 · 장평 95 · 자간 -5 · 줄간격 130% · 머리행 회색(#F2F2F2) 굵게
  머리말 = 왼쪽 지아이랩 로고 + 오른쪽 양식 번호·이름, 아래 보라 선(#6955A2)
  쪽 번호 = 아래 가운데 「- N -」
들여쓰기: 글머리 기호/번호 뒤에 탭을 넣고 문단은 음수 intent(내어쓰기) + 자동 탭(tabPr 1).
         → 둘째 줄부터 글자 첫머리에 정확히 맞는다(양쪽 정렬·대체 글꼴과 무관).
"""
import math
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from .mdforms import inline_runs, plain, cell_lines

HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 치수
PAGE_W, PAGE_H = 59528, 84188
MARGIN_L = MARGIN_R = 5669          # 20mm
MARGIN_T, MARGIN_HEAD = 2835, 4535  # 머리말 시작 10mm, 머리말 영역 16mm
MARGIN_B, MARGIN_FOOT = 2835, 2835
TEXT_W = PAGE_W - MARGIN_L - MARGIN_R   # 48190
TEXT_H = PAGE_H - MARGIN_T - MARGIN_HEAD - MARGIN_B - MARGIN_FOOT

PURPLE = '#6955A2'
# 브랜드(로고 색·머리말 문구) — build.py --brand 로 바꾼다
BRAND = dict(line=PURPLE, bar=PURPLE, band=PURPLE, band_text='#FFFFFF', num=PURPLE,
             meta_fill='#F4F3F8', label='표준용역체계', owner='지아이랩')
GREY_FILL = '#F2F2F2'

FONT_BODY = dict(hangul=6, latin=4, hanja=5, japanese=5, other=5, symbol=5, user=5)   # 함초롬돋움
FONT_TABLE = dict(hangul=2, latin=2, hanja=2, japanese=2, other=2, symbol=2, user=2)  # 맑은 고딕

SZ_BODY = 1100
SZ_CELL = 1000


# ---------------------------------------------------------------- 글자 폭 추정
def char_em(ch):
    o = ord(ch)
    if ch == ' ':
        return 0.30
    if ch in '.,:;\'"!|()[]{}·':
        return 0.32
    if ch in 'ilIjft1':
        return 0.35
    if ch in 'mwMW':
        return 0.85
    if o < 0x2000:
        return 0.64 if (ch.isupper() or ch.isdigit()) else 0.55
    return 1.0


def text_w(text, size, ratio=0.95, spacing=-0.05):
    # 장평 95 · 자간 -5 반영
    return sum(char_em(c) * ratio + (spacing if c != ' ' else 0) for c in text) * size


def longest_token_w(text, size):
    toks = re.split(r'\s+', text)
    return max((text_w(t, size) for t in toks if t), default=0)


# ---------------------------------------------------------------- 스타일 레지스트리
class Styles:
    def __init__(self, header_xml):
        self.header = header_xml
        self.next = {}
        for tag in ('charPr', 'paraPr', 'borderFill'):
            ids = [int(x) for x in re.findall(r'<hh:%s id="(\d+)"' % tag, header_xml)]
            self.next[tag] = max(ids) + 1
        self.items = {'charPr': [], 'paraPr': [], 'borderFill': []}
        self.cache = {}

    def _add(self, tag, key, builder):
        k = (tag, key)
        if k in self.cache:
            return self.cache[k]
        i = self.next[tag]
        self.next[tag] += 1
        self.items[tag].append(builder(i))
        self.cache[k] = i
        return i

    def char(self, size=SZ_BODY, bold=False, color='#000000', font='body', ratio=95, spacing=-5):
        fr = FONT_BODY if font == 'body' else FONT_TABLE
        key = (size, bold, color, font, ratio, spacing)

        def build(i):
            langs = ('hangul', 'latin', 'hanja', 'japanese', 'other', 'symbol', 'user')
            fref = ' '.join('%s="%d"' % (l, fr[l]) for l in langs)
            rat = ' '.join('%s="%d"' % (l, ratio) for l in langs)
            spc = ' '.join('%s="%d"' % (l, spacing) for l in langs)
            one = ' '.join('%s="100"' % l for l in langs)
            zero = ' '.join('%s="0"' % l for l in langs)
            b = '<hh:bold/>' if bold else ''
            return ('<hh:charPr id="%d" height="%d" textColor="%s" shadeColor="none" useFontSpace="0" useKerning="0" '
                    'symMark="NONE" borderFillIDRef="2"><hh:fontRef %s/><hh:ratio %s/><hh:spacing %s/><hh:relSz %s/>'
                    '<hh:offset %s/>%s<hh:underline type="NONE" shape="SOLID" color="#000000"/>'
                    '<hh:strikeout shape="NONE" color="#000000"/><hh:outline type="NONE"/>'
                    '<hh:shadow type="NONE" color="#C0C0C0" offsetX="10" offsetY="10"/></hh:charPr>'
                    % (i, size, color, fref, rat, spc, one, zero, b))
        return self._add('charPr', key, build)

    def para(self, align='JUSTIFY', left=0, intent=0, prev=0, nxt=0, line=160, keep_next=0,
             tab=0, border=None, keep_lines=0, word='KEEP_WORD'):
        key = (align, left, intent, prev, nxt, line, keep_next, tab, border, keep_lines, word)

        def build(i):
            def margin(mult):
                return ('<hh:margin><hc:intent value="%d" unit="HWPUNIT"/><hc:left value="%d" unit="HWPUNIT"/>'
                        '<hc:right value="0" unit="HWPUNIT"/><hc:prev value="%d" unit="HWPUNIT"/>'
                        '<hc:next value="%d" unit="HWPUNIT"/></hh:margin>'
                        '<hh:lineSpacing type="PERCENT" value="%d" unit="HWPUNIT"/>'
                        % (intent * mult, left * mult, prev * mult, nxt * mult, line))
            bf = border if border is not None else 2
            return ('<hh:paraPr id="%d" tabPrIDRef="%d" condense="0" fontLineHeight="0" snapToGrid="0" '
                    'suppressLineNumbers="0" checked="0" textDir="AUTO"><hh:align horizontal="%s" vertical="BASELINE"/>'
                    '<hh:heading type="NONE" idRef="0" level="0"/><hh:breakSetting breakLatinWord="KEEP_WORD" '
                    'breakNonLatinWord="%s" widowOrphan="0" keepWithNext="%d" keepLines="%d" pageBreakBefore="0" '
                    'lineWrap="BREAK"/><hh:autoSpacing eAsianEng="0" eAsianNum="0"/><hp:switch>'
                    '<hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">%s</hp:case>'
                    '<hp:default>%s</hp:default></hp:switch><hh:border borderFillIDRef="%d" offsetLeft="0" '
                    'offsetRight="0" offsetTop="0" offsetBottom="%d" connect="0" ignoreMargin="0"/></hh:paraPr>'
                    % (i, tab, align, word, keep_next, keep_lines, margin(1), margin(2), bf,
                       200 if border is not None else 0))
        return self._add('paraPr', key, build)

    def bf(self, left=None, right=None, top=None, bottom=None, fill=None):
        """선: None 이면 없음, (굵기mm, 색) 튜플."""
        key = (left, right, top, bottom, fill)

        def side(name, v):
            if v is None:
                return '<hh:%s type="NONE" width="0.1 mm" color="#000000"/>' % name
            return '<hh:%s type="SOLID" width="%s mm" color="%s"/>' % (name, v[0], v[1])

        def build(i):
            f = ''
            if fill:
                f = ('<hc:fillBrush><hc:winBrush faceColor="%s" hatchColor="#999999" alpha="0"/></hc:fillBrush>' % fill)
            return ('<hh:borderFill id="%d" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
                    '<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
                    '%s%s%s%s<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>%s</hh:borderFill>'
                    % (i, side('leftBorder', left), side('rightBorder', right), side('topBorder', top),
                       side('bottomBorder', bottom), f))
        return self._add('borderFill', key, build)

    def render_header(self):
        h = self.header
        for tag, plural in (('charPr', 'charProperties'), ('paraPr', 'paraProperties'), ('borderFill', 'borderFills')):
            add = ''.join(self.items[tag])
            m = re.search(r'<hh:%s itemCnt="(\d+)">' % plural, h)
            cnt = int(m.group(1)) + len(self.items[tag])
            h = h[:m.start()] + '<hh:%s itemCnt="%d">' % (plural, cnt) + h[m.end():]
            close = '</hh:%s>' % plural
            j = h.find(close)
            h = h[:j] + add + h[j:]
        h = re.sub(r'secCnt="\d+"', 'secCnt="1"', h)
        return h


# ---------------------------------------------------------------- 문단·표 XML
_ID = [1000000000]


def nid():
    _ID[0] += 1
    return _ID[0]


def run_xml(text, cpr):
    parts = text.split('\t')
    inner = '<hp:tab width="1000" leader="0" type="1"/>'.join(escape(p) for p in parts)
    return '<hp:run charPrIDRef="%d"><hp:t>%s</hp:t></hp:run>' % (cpr, inner)


def p_xml(ppr, runs_xml, page_break=False):
    return ('<hp:p id="0" paraPrIDRef="%d" styleIDRef="0" pageBreak="%d" columnBreak="0" merged="0">%s</hp:p>'
            % (ppr, 1 if page_break else 0, runs_xml or '<hp:run charPrIDRef="%d"/>' % 0))


class Doc:
    def __init__(self, styles, form_label, logo_px):
        self.S = styles
        self.out = []
        self.form_label = form_label
        self.logo_px = logo_px
        self.pending_break = False
        S = styles
        # 글자 모양
        self.c_body = S.char(SZ_BODY)
        self.c_body_b = S.char(SZ_BODY, bold=True)
        self.c_title = S.char(2000, bold=True, spacing=-3)
        self.c_h2 = S.char(1300, bold=True)
        self.c_art = S.char(1150, bold=True)
        self.c_h3 = S.char(1150, bold=True)
        self.c_note = S.char(950, color='#4D4D4D')
        self.c_note_b = S.char(950, bold=True, color='#4D4D4D')
        self.c_meta = S.char(900, color='#404040')
        self.c_meta_b = S.char(900, bold=True, color='#262626')
        self.c_cell = S.char(SZ_CELL, color='#000000', font='table')
        self.c_cell_b = S.char(SZ_CELL, bold=True, font='table')
        self.c_head = S.char(SZ_CELL, bold=True, font='table')
        self.c_band = S.char(1200, bold=True, color=BRAND['band_text'])
        self.c_hdr = S.char(850, color='#595959', font='table')
        self.c_hdr_b = S.char(850, bold=True, color=BRAND['num'], font='table')
        self.c_letter = S.char(2000, bold=True, spacing=0)
        self.c_sender = S.char(1500, bold=True, spacing=0)
        self.c_tiny = S.char(500)
        self.c_code = S.char(SZ_CELL, color='#404040', font='table')
        # 문단 모양
        self.p_title = S.para('CENTER', prev=0, nxt=500, line=130, keep_next=1)
        self.p_body = S.para('JUSTIFY', nxt=200)
        self.p_h2 = S.para('LEFT', prev=1300, nxt=400, line=130, keep_next=1)
        self.p_art = S.para('LEFT', prev=900, nxt=250, line=130, keep_next=1)
        self.p_h3 = S.para('LEFT', prev=700, nxt=250, line=130, keep_next=1)
        self.p_boldline = S.para('LEFT', prev=500, nxt=200, line=150, keep_next=1)
        self.p_center = S.para('CENTER', prev=500, nxt=300)
        self.p_right = S.para('RIGHT', prev=300, nxt=300)
        self.p_sender = S.para('CENTER', prev=1600, nxt=600)
        self.p_tbl = S.para('LEFT', nxt=0, line=100)
        self.p_gap = S.para('LEFT', line=100, nxt=700)
        self.p_tbl_last = S.para('LEFT', nxt=0, line=100)
        self.p_blank = S.para('LEFT', line=160)
        self.p_hdr = S.para('RIGHT', line=100)
        self.p_hdr_l = S.para('LEFT', line=100)

    # ---------------- 공통
    def add(self, xml):
        if self.pending_break and xml.startswith('<hp:p '):
            xml = xml.replace('pageBreak="0"', 'pageBreak="1"', 1)
            self.pending_break = False
        self.out.append(xml)

    def runs(self, text, c_norm, c_bold):
        return ''.join(run_xml(t, c_bold if b else c_norm) for t, b in inline_runs(text))

    def para(self, text, ppr=None, c_norm=None, c_bold=None):
        self.add(p_xml(ppr or self.p_body, self.runs(text, c_norm or self.c_body, c_bold or self.c_body_b)))

    def blank(self, n=1):
        for _ in range(n):
            self.add(p_xml(self.p_blank, run_xml('', self.c_body)))

    # ---------------- 목록(내어쓰기 + 자동 탭)
    def list_item(self, kind, level, marker, text, size=SZ_BODY, base_left=0, c_norm=None, c_bold=None,
                  line=160, nxt=120, hang=None):
        if kind == 'bullet':
            marker = '▪' if level == 0 else '-'
        lvl_hang = self.hang_for(marker, size) if hang is None else hang
        left = base_left + 600 + level * 1600
        ppr = self.S.para('JUSTIFY', left=left, intent=-lvl_hang, nxt=nxt, line=line, tab=1)
        c_norm = c_norm or self.c_body
        c_bold = c_bold or self.c_body_b
        self.add(p_xml(ppr, run_xml(marker + '\t', c_norm) + self.runs(text, c_norm, c_bold)))

    @staticmethod
    def hang_for(marker, size):
        w = text_w(marker, size, 1.0)
        return int(math.ceil((w + 0.45 * size) / 100.0) * 100)

    # ---------------- 표
    def table(self, header, rows, kind='normal'):
        S = self.S
        ncol = len(header)
        has_head = any(h.strip() for h in header)
        label_cols = set()
        hp_ = [plain(h).strip() for h in header]
        # 「라벨 | (빈칸) | 라벨 | (빈칸)」 머리행 = 머리행이 아니라 라벨-값 줄
        if ncol in (2, 4, 6) and all(hp_[i] for i in range(0, ncol, 2)) and not any(hp_[i] for i in range(1, ncol, 2)):
            has_head = False
            rows = [header] + rows
            label_cols = set(range(0, ncol, 2))
        elif (ncol == 2 and hp_[0] in ('항목', '구분', '빈칸', '단계', '문항', '역할')) or \
                (ncol >= 2 and not hp_[0] and rows and all(plain(r[0]) for r in rows)):
            label_cols = {0}
        label_col = bool(label_cols)
        all_rows = ([header] if has_head else []) + rows
        pad = 1020 + 500
        # 열 폭
        natw, minw = [], []
        for c in range(ncol):
            nat, mn = 0, 0
            for r_i, r in enumerate(all_rows):
                for ln in cell_lines(r[c]):
                    t = plain(ln)
                    w = text_w(t, SZ_CELL, 1.0, 0.0)   # 폭은 넉넉하게(줄바꿈 방지)
                    if r_i > 0 and (t.count(' · ') >= 1 or (len(rows) <= 2 and t.count('·') >= 2)):
                        # 「필수·권장·선택」 같은 선택지 안내는 접혀도 된다
                        widest = max(text_w(x.strip(), SZ_CELL, 1.0, 0.0) for x in t.split('·'))
                        w = min(w, widest * 2.2)
                        mn = max(mn, widest + text_w(' ·', SZ_CELL, 1.0, 0.0))
                    nat = max(nat, w)
                    if r_i == 0 or (label_col and c == 0):
                        mn = max(mn, min(w, TEXT_W * 0.30))
                    mn = max(mn, longest_token_w(t, SZ_CELL) * 1.15)
            natw.append(nat + pad)
            minw.append(max(mn + pad, 2600))
        W = TEXT_W
        # 좁은 열(번호·상태 등 짧은 값만): 남는 폭을 나눠 주지 않는다
        narrow = []
        for c in range(ncol):
            vals = [plain(' '.join(cell_lines(r[c]))) for r in rows if plain(r[c]).strip()]
            hd = plain(header[c])
            narrow.append(bool(vals) and len(hd) <= 4 and all(len(v) <= 8 for v in vals) and c not in label_cols
                          and not (label_cols and c - 1 in label_cols))   # 라벨 옆 값 칸은 넓게
        if ncol >= 3:
            for c in range(ncol):
                vals = [r[c] for r in rows if plain(r[c]).strip()]
                if not vals and c not in label_cols and not narrow[c]:
                    natw[c] = max(natw[c], W * 0.12)   # 빈 입력 칸에도 적을 폭을 준다
        for c in label_cols:
            narrow[c] = True
            natw[c] = min(max(natw[c], minw[c]), W * (0.3 if len(label_cols) == 1 else 0.18))
        if sum(natw) <= W:
            extra = W - sum(natw)
            wt = [0 if narrow[c] else natw[c] for c in range(ncol)]
            if not sum(wt):
                wt = natw[:]
            tot = sum(wt)
            widths = [n + extra * w / tot for n, w in zip(natw, wt)]
        elif sum(minw) >= W:
            widths = [m * W / sum(minw) for m in minw]
        else:
            rest = W - sum(minw)
            want = [max(n - m, 0) for n, m in zip(natw, minw)]
            tw = sum(want) or 1
            widths = [m + rest * w / tw for m, w in zip(minw, want)]
        widths = [int(w) for w in widths]
        widths[-1] += W - sum(widths)

        # 정렬: 짧은 열은 가운데, 숫자 열은 오른쪽
        aligns = []
        for c in range(ncol):
            vals = [plain(' '.join(cell_lines(r[c]))) for r in rows if plain(r[c]).strip()]
            if c in label_cols:
                aligns.append('CENTER')
            elif vals and all(re.fullmatch(r'[−\-+]?[\d,]+(\.\d+)?\s*(%|원|건|명|일|개월|인월|시간|점)?', v) for v in vals):
                aligns.append('RIGHT' if any(re.search(r'\d{1,3}(,\d{3})+', v) for v in vals) else 'CENTER')
            elif vals and max(text_w(v, SZ_CELL) for v in vals) <= max(widths[c] - pad, 0) * 0.98 and \
                    max(len(v) for v in vals) <= 12:
                aligns.append('CENTER')
            else:
                aligns.append('LEFT')

        thick = ('0.4', '#000000')
        thin = ('0.12', '#7F7F7F')
        nrow = len(all_rows) if has_head else len(rows)
        body_rows = all_rows if has_head else rows
        line_h = int(SZ_CELL * 1.3)

        rows_xml = []
        heights = []
        for ri, r in enumerate(body_rows):
            is_head = has_head and ri == 0
            empty = not any(plain(x).strip() for x in r)
            cells_xml = []
            row_lines = 1
            for ci in range(ncol):
                raw = r[ci]
                lines = cell_lines(raw)
                fill = GREY_FILL if (is_head or ci in label_cols) else None
                bfid = S.bf(left=thick if ci == 0 else thin, right=thick if ci == ncol - 1 else thin,
                            top=thick if ri == 0 else thin, bottom=thick if ri == nrow - 1 else thin, fill=fill)
                inner_w = widths[ci] - pad
                ps = []
                nlines = 0
                for ln in lines:
                    t = plain(ln)
                    nlines += max(1, math.ceil(text_w(t, SZ_CELL) / max(inner_w, 500) * 0.97)) if t else 1
                    if is_head:
                        ppr = S.para('CENTER', line=130, word='KEEP_WORD')
                        ps.append(p_xml(ppr, self.runs(ln, self.c_head, self.c_head)))
                        continue
                    m = re.match(r'^(\d+\.|[가-힣]\.|-|□|■|※)\s+(.*)$', ln)
                    al = 'CENTER' if ci in label_cols else aligns[ci]
                    if m and len(lines) > 1:
                        mk = '-' if m.group(1) == '-' else m.group(1)
                        hang = self.hang_for(mk, SZ_CELL)
                        ppr = S.para('LEFT', left=0, intent=-hang, line=130, tab=1)
                        ps.append(p_xml(ppr, run_xml(mk + '\t', self.c_cell) +
                                        self.runs(m.group(2), self.c_cell, self.c_cell_b)))
                    else:
                        ppr = S.para(al, line=130)
                        cn = self.c_cell_b if (label_col and ci == 0 and False) else self.c_cell
                        ps.append(p_xml(ppr, self.runs(ln, cn, self.c_cell_b) if ln else run_xml('', cn)))
                row_lines = max(row_lines, nlines)
                cells_xml.append((ci, bfid, ''.join(ps)))
            h = row_lines * line_h + 450
            if empty:
                h = max(h, 2000)
            elif not is_head and label_col and \
                    not any(plain(x).strip() for i, x in enumerate(r) if i not in label_cols):
                h = max(h, 1900)   # 라벨만 있고 적을 칸이 빈 행
            first = plain(r[0]).strip()
            if first.startswith(('서명', '날인', '확인 서명', '대표 서명')) or \
                    (not is_head and any(plain(x).strip() in ('(인)', '(서명)') for x in r)):
                h = max(h, 2600)
            heights.append(h)
            tcs = []
            for ci, bfid, inner in cells_xml:
                tcs.append('<hp:tc name="" header="%d" hasMargin="1" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
                           '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" '
                           'linkListIDRef="0" linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" '
                           'hasNumRef="0">%s</hp:subList><hp:cellAddr colAddr="%d" rowAddr="%d"/>'
                           '<hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="%d" height="%d"/>'
                           '<hp:cellMargin left="510" right="510" top="200" bottom="200"/></hp:tc>'
                           % (1 if is_head else 0, bfid, inner, ci, ri, widths[ci], h))
            rows_xml.append('<hp:tr>%s</hp:tr>' % ''.join(tcs))
        total_h = sum(heights)
        self._emit_table(rows_xml, len(body_rows), ncol, W, total_h, repeat=has_head)

    def _emit_table(self, rows_xml, nrow, ncol, width, height, repeat=True, inline_limit=14000, bf_tbl=None):
        inline = height <= inline_limit
        bf_tbl = bf_tbl or self.S.bf()
        pos = ('<hp:pos treatAsChar="%d" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
               'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
               % (1 if inline else 0))
        tbl = ('<hp:tbl id="%d" zOrder="%d" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" '
               'lock="0" dropcapstyle="None" pageBreak="%s" repeatHeader="%d" rowCnt="%d" colCnt="%d" cellSpacing="0" '
               'borderFillIDRef="%d" noAdjust="0"><hp:sz width="%d" widthRelTo="ABSOLUTE" height="%d" '
               'heightRelTo="ABSOLUTE" protect="0"/>%s<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
               '<hp:inMargin left="510" right="510" top="141" bottom="141"/>%s</hp:tbl>'
               % (nid(), len(self.out), 'CELL' if inline else 'TABLE', 1 if repeat else 0, nrow, ncol,
                  bf_tbl, width, height, pos, ''.join(rows_xml)))
        self.add(p_xml(self.p_tbl, '<hp:run charPrIDRef="%d">%s<hp:t/></hp:run>' % (self.c_body, tbl)))
        self.add(p_xml(self.p_gap, run_xml('', self.c_tiny)))

    def box(self, paras_xml, fill=None, left_bar=True, height=1500, top_line=False):
        """1×1 상자(작성 안내·밴드·도식)."""
        fill = fill or BRAND['meta_fill']
        bfid = self.S.bf(left=('1.0', BRAND['bar']) if left_bar else None, top=('0.12', '#BFBFBF') if top_line else None,
                         bottom=('0.12', '#BFBFBF') if top_line else None,
                         right=('0.12', '#BFBFBF') if top_line else None, fill=fill)
        tc = ('<hp:tc name="" header="0" hasMargin="1" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
              '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" '
              'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">%s</hp:subList>'
              '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
              '<hp:cellSz width="%d" height="%d"/><hp:cellMargin left="850" right="700" top="350" bottom="350"/></hp:tc>'
              % (bfid, paras_xml, TEXT_W, height))
        self._emit_table(['<hp:tr>%s</hp:tr>' % tc], 1, 1, TEXT_W, height, repeat=False, inline_limit=10 ** 9)

    def rule(self):
        bfid = self.S.bf(bottom=('0.5', '#000000'))
        tc = ('<hp:tc name="" header="0" hasMargin="1" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
              '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" '
              'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">%s</hp:subList>'
              '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
              '<hp:cellSz width="%d" height="300"/><hp:cellMargin left="0" right="0" top="0" bottom="0"/></hp:tc>'
              % (bfid, p_xml(self.S.para('LEFT', line=100), run_xml('', self.c_tiny)), TEXT_W))
        self._emit_table(['<hp:tr>%s</hp:tr>' % tc], 1, 1, TEXT_W, 300, repeat=False, inline_limit=10 ** 9)

    def band(self, text, fill=None):
        fill = fill or BRAND['band']
        ppr = self.S.para('LEFT', line=130)
        bfid = self.S.bf(fill=fill)
        tc = ('<hp:tc name="" header="0" hasMargin="1" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
              '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" '
              'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">%s</hp:subList>'
              '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
              '<hp:cellSz width="%d" height="1900"/><hp:cellMargin left="850" right="500" top="250" bottom="250"/></hp:tc>'
              % (bfid, p_xml(ppr, run_xml(text, self.c_band)), TEXT_W))
        self._emit_table(['<hp:tr>%s</hp:tr>' % tc], 1, 1, TEXT_W, 1900, repeat=False, inline_limit=10 ** 9)

    # ---------------- 머리말·구역 정의
    def header_ctrl(self):
        S = self.S
        lw_px, lh_px = self.logo_px
        logo_h = 1250
        logo_w = int(logo_h * lw_px / lh_px)
        org_w, org_h = lw_px * 75, lh_px * 75
        pic = ('<hp:pic id="%d" zOrder="0" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" '
               'lock="0" dropcapstyle="None" href="" groupLevel="0" instid="%d" reverse="0"><hp:offset x="0" y="0"/>'
               '<hp:orgSz width="%d" height="%d"/><hp:curSz width="%d" height="%d"/><hp:flip horizontal="0" vertical="0"/>'
               '<hp:rotationInfo angle="0" centerX="%d" centerY="%d" rotateimage="1"/><hp:renderingInfo>'
               '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
               '<hc:scaMatrix e1="%.6f" e2="0" e3="0" e4="0" e5="%.6f" e6="0"/>'
               '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
               '<hc:img binaryItemIDRef="image1" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
               '<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="%d" y="0"/><hc:pt2 x="%d" y="%d"/><hc:pt3 x="0" y="%d"/></hp:imgRect>'
               '<hp:imgClip left="0" right="%d" top="0" bottom="%d"/><hp:inMargin left="0" right="0" top="0" bottom="0"/>'
               '<hp:imgDim dimwidth="%d" dimheight="%d"/><hp:effects/>'
               '<hp:sz width="%d" widthRelTo="ABSOLUTE" height="%d" heightRelTo="ABSOLUTE" protect="0"/>'
               '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
               'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
               '<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:shapeComment>%s 로고</hp:shapeComment></hp:pic>'
               % (nid(), nid(), org_w, org_h, logo_w, logo_h, logo_w // 2, logo_h // 2,
                  logo_w / org_w, logo_h / org_h, org_w, org_w, org_h, org_h, org_w, org_h, org_w, org_h,
                  logo_w, logo_h, escape(BRAND['owner'])))
        bf_cell = S.bf(bottom=('0.4', BRAND['line']))
        w1 = 14000
        w2 = TEXT_W - w1
        num, name = self.form_label

        def tc(ci, w, inner, valign='BOTTOM'):
            return ('<hp:tc name="" header="0" hasMargin="1" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
                    '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="%s" linkListIDRef="0" '
                    'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">%s</hp:subList>'
                    '<hp:cellAddr colAddr="%d" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
                    '<hp:cellSz width="%d" height="1900"/><hp:cellMargin left="0" right="0" top="0" bottom="250"/></hp:tc>'
                    % (bf_cell, valign, inner, ci, w))
        left_p = p_xml(self.p_hdr_l, '<hp:run charPrIDRef="%d">%s<hp:t/></hp:run>' % (self.c_hdr, pic))
        right_p = p_xml(self.p_hdr, run_xml(BRAND['label'] + '  |  ', self.c_hdr) + run_xml(num, self.c_hdr_b) +
                        run_xml('  ' + name, self.c_hdr))
        tbl = ('<hp:tbl id="%d" zOrder="1" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
               'dropcapstyle="None" pageBreak="CELL" repeatHeader="0" rowCnt="1" colCnt="2" cellSpacing="0" '
               'borderFillIDRef="%d" noAdjust="0"><hp:sz width="%d" widthRelTo="ABSOLUTE" height="1900" '
               'heightRelTo="ABSOLUTE" protect="0"/><hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" '
               'allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" '
               'vertOffset="0" horzOffset="0"/><hp:outMargin left="0" right="0" top="0" bottom="0"/>'
               '<hp:inMargin left="0" right="0" top="0" bottom="0"/><hp:tr>%s%s</hp:tr></hp:tbl>'
               % (nid(), S.bf(), TEXT_W, tc(0, w1, left_p), tc(1, w2, right_p)))
        hp = p_xml(self.p_hdr_l, '<hp:run charPrIDRef="%d">%s<hp:t/></hp:run>' % (self.c_hdr, tbl))
        return ('<hp:ctrl><hp:header id="1" applyPageType="BOTH"><hp:subList id="" textDirection="HORIZONTAL" '
                'lineWrap="BREAK" vertAlign="TOP" linkListIDRef="0" linkListNextIDRef="0" textWidth="%d" '
                'textHeight="%d" hasTextRef="0" hasNumRef="0">%s</hp:subList></hp:header></hp:ctrl>'
                % (TEXT_W, MARGIN_HEAD, hp))

    def sec_pr(self):
        return ('<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000" tabStopVal="4000" '
                'tabStopUnit="HWPUNIT" outlineShapeIDRef="1" memoShapeIDRef="0" textVerticalWidthHead="0" '
                'masterPageCnt="0"><hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
                '<hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
                '<hp:visibility hideFirstHeader="0" hideFirstFooter="0" hideFirstMasterPage="0" border="SHOW_ALL" '
                'fill="SHOW_ALL" hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
                '<hp:lineNumberShape restartType="0" countBy="0" distance="0" startNumber="0"/>'
                '<hp:pagePr landscape="WIDELY" width="%d" height="%d" gutterType="LEFT_ONLY">'
                '<hp:margin header="%d" footer="%d" gutter="0" left="%d" right="%d" top="%d" bottom="%d"/></hp:pagePr>'
                '<hp:footNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/>'
                '<hp:noteLine length="-1" type="SOLID" width="0.12 mm" color="#000000"/>'
                '<hp:noteSpacing betweenNotes="284" belowLine="568" aboveLine="852"/>'
                '<hp:numbering type="CONTINUOUS" newNum="1"/><hp:placement place="EACH_COLUMN" beneathText="0"/>'
                '</hp:footNotePr><hp:endNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" '
                'supscript="0"/><hp:noteLine length="0" type="NONE" width="0.12 mm" color="#000000"/>'
                '<hp:noteSpacing betweenNotes="0" belowLine="576" aboveLine="864"/>'
                '<hp:numbering type="CONTINUOUS" newNum="1"/><hp:placement place="END_OF_DOCUMENT" beneathText="0"/>'
                '</hp:endNotePr><hp:pageBorderFill type="BOTH" borderFillIDRef="1" textBorder="PAPER" headerInside="0" '
                'footerInside="0" fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" bottom="1417"/>'
                '</hp:pageBorderFill><hp:pageBorderFill type="EVEN" borderFillIDRef="1" textBorder="PAPER" '
                'headerInside="0" footerInside="0" fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" '
                'bottom="1417"/></hp:pageBorderFill><hp:pageBorderFill type="ODD" borderFillIDRef="1" textBorder="PAPER" '
                'headerInside="0" footerInside="0" fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" '
                'bottom="1417"/></hp:pageBorderFill></hp:secPr>'
                % (PAGE_W, PAGE_H, MARGIN_HEAD, MARGIN_FOOT, MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B))


# ---------------------------------------------------------------- 블록 → 문서
SIGN_RIGHT = re.compile(r'\((인|서명)\)\s*$')
SENDER = re.compile(r'\(직인\)\s*$')
DATE_ONLY = re.compile(r'^(20\s+\.\s+\.\s+\.|20\d\d\. ?\d{1,2}\. ?\d{1,2}\.)$')
CLOSING = re.compile(r'^(위와 같이|위 (용역|사람|계획|내용|사항|금액)).*(합니다|알립니다|바랍니다|확인합니다|서약합니다|청구합니다)\.$')


def render_form(form, title_meta, header_xml, logo_px):
    """form: {'code','stem','md'} → (section_xml, header_xml)"""
    from .mdforms import parse_blocks
    blocks = parse_blocks(form['md'])
    S = Styles(header_xml)
    num = form['code']
    title = next((b[1] for b in blocks if b[0] == 'h1'), form['stem'])
    D = Doc(S, (num, plain(title)), logo_px)

    BYEOLJI = {}   # 서버판: 엑셀 별지 안내는 쓰지 않는다
    bj_keys = BYEOLJI.get(num, []) if '엑셀' in title_meta.get('tool', '') else []
    bj_done = set()

    def byeolji_note(heading):
        h = plain(heading)
        for key in bj_keys:
            if key not in bj_done and (key in h or re.sub(r'^\d+\.\s*', '', key) in h):
                bj_done.add(key)
                what = '문항별 판정과 결과 표는' if num == '06-2' else '행이 많으면'
                note = '%s 엑셀 별지(%s_별지.xlsx)에 적어 붙인다.' % (what, form['stem'])
                hang = D.hang_for('※', 950)
                ppr = S.para('JUSTIFY', left=0, intent=-hang, nxt=150, line=150, tab=1, keep_next=1)
                D.add(p_xml(ppr, run_xml('※	', D.c_note) + run_xml(note, D.c_note)))
                return

    is_letter = any(b[0] == 'para' and b[1].startswith('**[회사명]**') for b in blocks)
    seen_title = False
    in_example = False
    after_h3 = False
    k = 0
    while k < len(blocks):
        b = blocks[k]
        t = b[0]
        nxt = blocks[k + 1] if k + 1 < len(blocks) else None
        if t == 'h1':
            if not seen_title:
                seen_title = True
                D.para(b[1], D.p_title, D.c_title, D.c_title)
                # 제목 바로 뒤 인용 = 작성 안내 상자
                if nxt and nxt[0] == 'quote':
                    meta_ps = []
                    for li, ln in enumerate(nxt[1]):
                        ppr = S.para('LEFT', line=140, nxt=60)
                        meta_ps.append(p_xml(ppr, D.runs(ln, D.c_meta, D.c_meta_b)))
                    D.box(''.join(meta_ps), height=1200 + 900 * len(nxt[1]))
                    D.blank()
                    k += 2
                    continue
            else:
                if '예시' in b[1]:
                    D.pending_break = True
                    in_example = True
                D.band(plain(b[1]), fill=BRAND['band'] if '예시' in b[1] else '#404040')
            k += 1
            continue
        if t == 'pagebreak':
            D.pending_break = True
            k += 1
            continue
        if t == 'h2':
            txt = b[1]
            if txt.strip() == '작성 예시':
                D.pending_break = True
                in_example = True
                D.band('작성 예시')
            elif re.match(r'^제\s*\d+\s*조', txt):
                D.para(txt, D.p_art, D.c_art, D.c_art)
            else:
                D.para(txt, D.p_h2, D.c_h2, D.c_h2)
                if not in_example:
                    byeolji_note(txt)
                if nxt is None or nxt[0] in ('h2', 'h1', 'pagebreak'):
                    D.blank(3)   # 적을 자리
            k += 1
            continue
        if t == 'h3':
            D.para(b[1], D.p_h3, D.c_h3, D.c_h3)
            if not in_example:
                byeolji_note(b[1])
            if nxt is None or nxt[0] in ('h2', 'h3', 'h1', 'pagebreak'):
                D.blank(2)   # 적을 자리
            k += 1
            continue
        if t == 'quote':
            for ln in b[1]:
                hang = D.hang_for('※', 950)
                ppr = S.para('JUSTIFY', left=0, intent=-hang, prev=100, nxt=150, line=150, tab=1)
                D.add(p_xml(ppr, run_xml('※\t', D.c_note) + D.runs(ln, D.c_note, D.c_note_b)))
            k += 1
            continue
        if t == 'table':
            D.table(b[1], b[2])
            k += 1
            continue
        if t == 'code':
            body = '\n'.join(b[1]).strip()
            ppr = S.para('LEFT', line=140)
            ps = ''.join(p_xml(ppr, run_xml(ln, D.c_code)) for ln in (body.splitlines() or ['']))
            D.box(ps, fill='#FAFAFA', left_bar=False, height=3200, top_line=True)
            D.blank()
            k += 1
            continue
        if t == 'list':
            _, kind, level, marker, text = b
            # 같은 목록 묶음에서 가장 넓은 번호에 맞춰 내어쓰기 폭 통일
            j = k
            group = []
            while j < len(blocks) and blocks[j][0] == 'list' and blocks[j][2] == level and blocks[j][1] == kind:
                group.append(blocks[j])
                j += 1
            hang = None
            if kind == 'olist':
                hang = max(D.hang_for(g[3], SZ_BODY) for g in group)
            for g in group:
                D.list_item(g[1], g[2], g[3], g[4], hang=hang)
            k = j
            if j < len(blocks) and blocks[j][0] not in ('list',):
                D.add(p_xml(S.para('LEFT', line=100, nxt=0), run_xml('', D.c_tiny)))
            continue
        if t == 'hr':
            D.rule()
            k += 1
            continue
        if t == 'para':
            txt = b[1]
            pt = plain(txt)
            if is_letter and txt.startswith('**[회사명]**'):
                D.para(txt, S.para('CENTER', line=130, nxt=150), D.c_letter, D.c_letter)
            elif is_letter and nxt and nxt[0] == 'hr' and k > 0 and blocks[k - 1][1:2] and \
                    str(blocks[k - 1][1]).startswith('**[회사명]**'):
                D.para(txt, S.para('CENTER', line=130, nxt=100), D.c_meta, D.c_meta_b)
            elif SENDER.search(pt):
                D.para(txt, D.p_sender, D.c_sender, D.c_sender)
            elif SIGN_RIGHT.search(pt):
                D.para(txt, D.p_right)
            elif DATE_ONLY.match(pt) and not in_example:
                D.para(txt, D.p_center)
            elif CLOSING.match(pt) and not in_example:
                D.para(txt, S.para('CENTER', prev=700, nxt=500))
            elif re.fullmatch(r'\*\*[^*]+\*\*', txt):
                D.para(txt, D.p_boldline, D.c_body_b, D.c_body_b)
            else:
                D.para(txt)
            k += 1
            continue
        k += 1

    body = ''.join(D.out)
    # 첫 문단에 구역 정의·쪽 번호·머리말을 심는다
    first_end = body.find('>') + 1
    ctrl = ('<hp:run charPrIDRef="%d">%s<hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" '
            'sameSz="1" sameGap="0"/></hp:ctrl></hp:run><hp:run charPrIDRef="%d"><hp:ctrl>'
            '<hp:pageNum pos="BOTTOM_CENTER" formatType="DIGIT" sideChar="-"/></hp:ctrl>%s</hp:run>'
            % (D.c_body, D.sec_pr(), D.c_body, D.header_ctrl()))
    body = body[:first_end] + ctrl + body[first_end:]
    ns = ('xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
          'xmlns:hp10="http://www.hancom.co.kr/hwpml/2016/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
          'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" '
          'xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history" xmlns:hm="http://www.hancom.co.kr/hwpml/2011/master-page" '
          'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf" xmlns:dc="http://purl.org/dc/elements/1.1/" '
          'xmlns:opf="http://www.idpf.org/2007/opf/" xmlns:ooxmlchart="http://www.hancom.co.kr/hwpml/2016/ooxmlchart" '
          'xmlns:hwpunitchar="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar" xmlns:epub="http://www.idpf.org/2007/ops" '
          'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"')
    sec = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><hs:sec %s>%s</hs:sec>' % (ns, body)
    return sec, S.render_header(), plain(title)


RDF = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
       '<rdf:Description rdf:about=""><ns0:hasPart xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" rdf:resource="Contents/header.xml"/></rdf:Description>'
       '<rdf:Description rdf:about="Contents/header.xml"><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#HeaderFile"/></rdf:Description>'
       '<rdf:Description rdf:about=""><ns0:hasPart xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" rdf:resource="Contents/section0.xml"/></rdf:Description>'
       '<rdf:Description rdf:about="Contents/section0.xml"><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#SectionFile"/></rdf:Description>'
       '<rdf:Description rdf:about=""><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#Document"/></rdf:Description></rdf:RDF>')


def write_hwpx(out_path, tpl_zip, section_xml, header_xml, logo_png, title):
    tz = zipfile.ZipFile(tpl_zip)
    ns = re.search(r'<opf:package [^>]*>', tz.read('Contents/content.hpf').decode('utf-8')).group(0)
    hpf = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>%s<opf:metadata><opf:title>%s</opf:title>'
           '<opf:language>ko</opf:language><opf:meta name="creator" content="text">%s</opf:meta>'
           '</opf:metadata><opf:manifest><opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>'
           '<opf:item id="image1" href="BinData/image1.png" media-type="image/png" isEmbeded="1"/>'
           '<opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>'
           '<opf:item id="settings" href="settings.xml" media-type="application/xml"/></opf:manifest>'
           '<opf:spine><opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/>'
           '</opf:spine></opf:package>' % (ns, escape(title), escape(BRAND['owner'])))
    container = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><ocf:container '
                 'xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" '
                 'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf"><ocf:rootfiles>'
                 '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>'
                 '</ocf:rootfiles></ocf:container>')
    settings = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><ha:HWPApplicationSetting '
                'xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
                'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0">'
                '<ha:CaretPosition listIDRef="0" paraIDRef="0" pos="0"/></ha:HWPApplicationSetting>')
    with zipfile.ZipFile(out_path, 'w') as z:
        z.writestr(zipfile.ZipInfo('mimetype'), 'application/hwp+zip', compress_type=zipfile.ZIP_STORED)
        z.writestr('version.xml', tz.read('version.xml'), compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('META-INF/container.xml', container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('META-INF/manifest.xml', tz.read('META-INF/manifest.xml'), compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('META-INF/container.rdf', RDF, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('Contents/content.hpf', hpf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('Contents/header.xml', header_xml, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('Contents/section0.xml', section_xml, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('BinData/image1.png', Path(logo_png).read_bytes(), compress_type=zipfile.ZIP_STORED)
        z.writestr('settings.xml', settings, compress_type=zipfile.ZIP_DEFLATED)
