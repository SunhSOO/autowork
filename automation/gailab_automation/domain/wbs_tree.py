"""WBS 상위·하위 관계: 어떤 작업이 어떤 작업의 하위인지 (일정과 업무 화면·엑셀·진행율 평균이 같은 규칙을 쓴다).

관계를 정하는 방법 두 가지
  1) 직접 연결 — 작업 노트의 parent(상위 작업 번호). 화면에서 '상위 작업'을 고르거나 task-parent 명령, WBS CSV 의 parent 열로 정한다.
  2) 자동 — parent 가 없으면 작업 번호의 앞부분이 같은 가장 가까운 작업 아래로 본다.
     예) WBS-1.1.2 → WBS-1.1 → WBS-1 (그 번호의 작업이 있을 때). 직접 연결이 있으면 그것이 우선.
상위가 없는 작업이 맨 위(L1)다. 레벨은 4단계(A~D 열)까지.
"""
from __future__ import annotations

import re

from .vault import unlink

MAX_DEPTH = 4   # WBS 레벨 수 (엑셀 A~D 열)


# 작업 번호에서 숫자 마디를 꺼낸다. 예: 'WBS-2.1' → [2, 1], 'WBS-5' → [5]
def id_nums(tid: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", tid)]


# 정렬 키: 번호 마디 순서대로 (WBS-2 < WBS-2.1 < WBS-10), 번호가 없으면 맨 뒤.
def natural(tid: str):
    return (id_nums(tid) or [10 ** 6], tid)


# 직접 연결한 상위 작업 번호. 없거나 존재하지 않는 작업이면 ''.  예: {'parent': '[[WBS-1.1]]'} → 'WBS-1.1'
def explicit_parent(tid: str, meta: dict, tasks: dict) -> str:
    par = unlink(meta["parent"]) if meta.get("parent") else ""
    return par if par and par != tid and par in tasks else ""


# 모든 작업의 상위 작업 번호 {작업: 상위 or None}. 직접 연결 → 번호 앞부분 → None 순.
# 직접 연결끼리 고리(A→B→A)가 생기면 고리 안의 직접 연결 하나를 풀어 번호로 판단하는 쪽으로 되돌린다 (번호로 정한 관계는 고리가 될 수 없다).
def resolve_parents(tasks: dict[str, dict]) -> dict[str, str | None]:
    by_nums: dict[tuple, str] = {}
    for tid in sorted(tasks, key=natural):
        n = tuple(id_nums(tid))
        if n:
            by_nums.setdefault(n, tid)
    inferred: dict[str, str | None] = {}
    for tid in tasks:
        nums = id_nums(tid)
        inferred[tid] = next((by_nums[tuple(nums[:k])] for k in range(len(nums) - 1, 0, -1)
                              if tuple(nums[:k]) in by_nums and by_nums[tuple(nums[:k])] != tid), None)
    explicit = {tid: explicit_parent(tid, m, tasks) for tid, m in tasks.items()}
    out = {tid: (explicit[tid] or inferred[tid]) for tid in tasks}
    for _ in range(len(tasks) + 1):   # 고리가 없어질 때까지 (한 번에 하나씩 푼다)
        loop = _find_loop(out)
        if not loop:
            break
        fix = next((t for t in loop if explicit[t]), loop[0])
        explicit[fix] = ""
        out[fix] = inferred[fix]
    return out


# 상위를 따라 올라가다 같은 작업을 다시 만나면 그 고리에 속한 작업들을 돌려준다. 없으면 [].
def _find_loop(parents: dict[str, str | None]) -> list[str]:
    for start in parents:
        path, cur = [], start
        while cur and cur not in path:
            path.append(cur)
            cur = parents.get(cur)
        if cur:
            return path[path.index(cur):]
    return []


def depth_of(tid: str, parents: dict[str, str | None]) -> int:
    """맨 위가 1. 예: WBS-1 → 1, WBS-1.1.1 → 3"""
    d, cur = 1, parents.get(tid)
    while cur:
        d, cur = d + 1, parents.get(cur)
    return d


def descendants(tid: str, parents: dict[str, str | None]) -> set[str]:
    out: set[str] = set()
    changed = True
    while changed:
        changed = False
        for t, par in parents.items():
            if par and (par == tid or par in out) and t not in out:
                out.add(t)
                changed = True
    return out
