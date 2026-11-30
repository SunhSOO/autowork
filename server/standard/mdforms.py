"""표준용역체계 양식 전체 md 를 양식별로 나누고 블록 단위로 파싱한다.

블록 종류
  ('h1', text) ('h2', text) ('h3', text)
  ('quote', [line...])            > 인용(작성 안내)
  ('table', header[list], rows[list[list]])
  ('list', kind, level, marker, text)   kind: bullet|check|olist
  ('para', text)                  일반 문단(줄마다 하나)
  ('hr',)                         --- (뒤에 ## 제목이 오면 'pagebreak' 로 바뀐다)
  ('pagebreak',)
  ('code', [line...])
"""
import re
from pathlib import Path

FORM_SPLIT = re.compile(r'<!-- ===== (.+?)\.md ===== -->')


def split_forms(text):
    parts = FORM_SPLIT.split(text)
    forms = []
    for stem, body in zip(parts[1::2], parts[2::2]):
        body = body.replace('<div style="page-break-before:always"></div>', '').strip() + '\n'
        code = stem.split('_')[0]
        forms.append({'code': code, 'stem': stem, 'md': body})
    return forms


def load_classification(path):
    """양식_작성도구_분류.md → {code: {'name','abbr','tool'}} 와 별지 설명."""
    text = Path(path).read_text(encoding='utf-8')
    info, extra = {}, {}
    sec = None
    for line in text.splitlines():
        if line.startswith('## '):
            sec = line[3:]
            continue
        if not line.startswith('| ') or line.startswith('| ---') or line.startswith('| 파일'):
            continue
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if sec and sec.startswith('5.') and len(cells) == 4:
            info[cells[0]] = {'name': cells[1], 'abbr': cells[2], 'tool': cells[3]}
        if sec and sec.startswith('2.') and len(cells) == 4:
            extra[cells[0]] = cells[3]
    return info, extra


def split_row(line):
    s = line.strip()
    if s.startswith('|'):
        s = s[1:]
    if s.endswith('|'):
        s = s[:-1]
    # 셀 안 \| 는 없다고 가정
    return [c.strip() for c in s.split('|')]


LIST_RE = re.compile(r'^(\s*)(- \[( |x|X)\] |\[( |x|X)\] |- |(\d+)\. |([가-힣])\. )(.*)$')


def parse_blocks(md):
    lines = md.splitlines()
    blocks = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.rstrip()
        if not s.strip():
            i += 1
            continue
        if s.startswith('```'):
            buf = []
            i += 1
            while i < n and not lines[i].startswith('```'):
                buf.append(lines[i])
                i += 1
            i += 1
            blocks.append(('code', buf))
            continue
        if s.startswith('|'):
            rows = []
            while i < n and lines[i].strip().startswith('|'):
                rows.append(split_row(lines[i]))
                i += 1
            header = rows[0]
            body = [r for r in rows[1:] if not all(re.fullmatch(r':?-{3,}:?', c) for c in r)]
            ncol = len(header)
            body = [(r + [''] * ncol)[:ncol] for r in body]
            blocks.append(('table', header, body))
            continue
        if s.startswith('>'):
            buf = []
            while i < n and lines[i].startswith('>'):
                buf.append(lines[i][1:].strip())
                i += 1
            blocks.append(('quote', buf))
            continue
        m = re.match(r'^(#{1,4}) (.*)$', s)
        if m:
            lvl = len(m.group(1))
            blocks.append(('h%d' % min(lvl, 3), m.group(2).strip()))
            i += 1
            continue
        if s.strip() == '---':
            blocks.append(('hr',))
            i += 1
            continue
        m = LIST_RE.match(s)
        if m:
            indent = len(m.group(1).replace('\t', '    '))
            level = 1 if indent >= 2 else 0
            tok = m.group(2)
            text = m.group(7)
            if tok.startswith('- [') or tok.startswith('['):
                checked = (m.group(3) or m.group(4) or ' ').lower() == 'x'
                blocks.append(('list', 'check', level, '■' if checked else '□', text))
            elif tok == '- ':
                # "- 가. 내용" 은 가. 번호 항목으로 본다
                mm = re.match(r'^([가-힣]|\d+)\. (.*)$', text)
                if mm and level >= 1:
                    blocks.append(('list', 'olist', level, mm.group(1) + '.', mm.group(2)))
                else:
                    blocks.append(('list', 'bullet', level, None, text))
            else:
                marker = tok.strip()
                blocks.append(('list', 'olist', level, marker, text))
            i += 1
            continue
        blocks.append(('para', s.strip()))
        i += 1
    # --- 뒤에 ## 제목(또는 # 제목)이 오면 쪽 나눔
    out = []
    for k, b in enumerate(blocks):
        if b[0] == 'hr':
            nxt = blocks[k + 1] if k + 1 < len(blocks) else None
            if nxt is None:
                continue
            if nxt[0] in ('h1', 'h2'):
                out.append(('pagebreak',))
                continue
        out.append(b)
    return out


INLINE_RE = re.compile(r'(\*\*.+?\*\*)')


def inline_runs(text):
    """'**굵게**' 를 (글자, 굵게) 조각으로. 백틱은 걷어낸다."""
    text = text.replace('`', '')
    runs = []
    for part in INLINE_RE.split(text):
        if not part:
            continue
        if part.startswith('**') and part.endswith('**') and len(part) > 4:
            runs.append((part[2:-2], True))
        else:
            runs.append((part.replace('**', ''), False))
    return runs


def plain(text):
    return ''.join(t for t, _ in inline_runs(text))


def cell_lines(cell):
    return [x.strip() for x in re.split(r'<br\s*/?>', cell)]
