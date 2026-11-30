// A copy-and-paste route for AI tools that cannot reach the report server (ChatGPT and others).
const KEYS = ['done', 'progress', 'next', 'other', 'issues'];
const LABELS = ['이번 주 수행 업무', '진행 중인 업무', '다음 주 계획', '기타 업무', '이슈사항'];

const plain = sections => ({sections: KEYS.map((key, i) => ({key, items: (sections?.[i]?.items || []).map(item => ({
  title: item.title, details: item.details || [], dates: item.dates || []}))}))});

export function buildPrompt({project, guidelines, week, sections}) {
  const end = new Date(week + 'T00:00:00Z');
  end.setUTCDate(end.getUTCDate() + 6);
  const example = {sections: KEYS.map((key, i) => ({key, items: i ? [] : [{title: '업무 제목', details: ['세부 내용'], dates: [week]}]}))};
  return `지아이랩 주간보고 초안을 작성해 주세요.
- 프로젝트: ${project}
- 보고 기간: ${week} ~ ${end.toISOString().slice(0, 10)} (한국 시간)

[작성 가이드라인]
${guidelines}

[작성 방법]
1. 내가 이 대화에 제공하는 업무 메모·대화·작업 기록만 근거로 사용하세요. 파일이나 Git 기록을 볼 수 있는 도구라면 내가 허용한 작업 폴더만 읽으세요. 없는 업무, 수치, 결과를 만들지 마세요.
2. 항목: ${KEYS.map((key, i) => `${key}=${LABELS[i]}`).join(', ')}.
3. 업무마다 title(개조식 제목)과 details(세부 내용 목록)를 작성하세요. 근거로 확인한 실제 수행일(다음 주 계획은 예정일)은 dates에 YYYY-MM-DD로 적고, 모르면 빈 배열로 두세요. 대화 날짜나 오늘 날짜를 수행일로 넣지 마세요.
4. 아래 기존 보고 내용은 보존하고 새 업무를 합치세요. 같은 업무를 중복해서 추가하지 마세요.
5. 근거가 부족하면 먼저 질문하세요. 정리가 끝나면 설명 없이 [답변 형식]과 같은 JSON 하나만 코드 블록으로 답하세요.

[기존 보고]
${JSON.stringify(plain(sections))}

[답변 형식]
${JSON.stringify(example)}

업무 기록은 이 메시지 다음에 보내겠습니다.`;
}

function jsonPart(text) {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/i);
  const body = (fenced ? fenced[1] : text).trim();
  const start = body.search(/[[{]/);
  const end = Math.max(body.lastIndexOf('}'), body.lastIndexOf(']'));
  if (start < 0 || end < start) throw Error('AI 답변에서 JSON을 찾지 못했습니다. 답변 형식의 JSON 전체를 붙여넣어 주세요.');
  try { return JSON.parse(body.slice(start, end + 1)); }
  catch { throw Error('AI 답변의 JSON 형식이 올바르지 않습니다. 코드 블록 전체를 빠짐없이 붙여넣어 주세요.'); }
}

const realDate = d => typeof d === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d) && new Date(d + 'T00:00:00Z').toISOString().slice(0, 10) === d;

// Turn a pasted AI answer into the editor's five sections, or explain what is wrong with it.
export function parseAnswer(text) {
  const data = jsonPart(String(text || ''));
  const list = Array.isArray(data) ? data : data?.sections;
  if (!Array.isArray(list)) throw Error('JSON에 sections 목록이 없습니다. 답변 형식대로 다시 요청해 주세요.');
  const found = new Map();
  for (const section of list) {
    const index = KEYS.indexOf(section?.key) >= 0 ? KEYS.indexOf(section.key) : LABELS.indexOf(section?.key);
    if (index < 0) continue;
    const items = found.get(index) || [];
    for (const raw of Array.isArray(section.items) ? section.items : []) {
      const title = String(raw?.title ?? '').trim();
      const details = (Array.isArray(raw?.details) ? raw.details : String(raw?.details ?? '').split('\n'))
        .map(v => String(v).replace(/^\s*(?:[-•·*]|\d+[.)])\s+/, '').trim()).filter(Boolean);
      if (!title) {
        if (details.length) throw Error(`${LABELS[index]}에 제목이 없는 업무가 있습니다. AI에게 title을 채워 달라고 요청해 주세요.`);
        continue;
      }
      const dates = [...new Set((Array.isArray(raw?.dates) ? raw.dates : []).filter(realDate))].sort();
      items.push({title, details, ...(dates.length ? {dates} : {})});
    }
    found.set(index, items);
  }
  if (!found.size) throw Error('done, progress, next, other, issues 항목을 찾지 못했습니다. 답변 형식대로 다시 요청해 주세요.');
  return KEYS.map((key, i) => {
    const items = found.get(i) || [];
    return {key, none: items.length === 0, items};
  });
}
