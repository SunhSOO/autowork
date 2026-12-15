"""계정 역할: 관리자(admin)·대표(ceo)·직원(employee).

대표는 회사 전체를 「보는」 사람이다. 모든 프로젝트와 모든 직원의 주간보고·현황을 보고 취합본을 내려받고,
어느 프로젝트의 직원에게나 업무 지시를 보낼 수 있다. 직원 관리·연결 설정·종합보고 작성·확정처럼
회사 설정과 다른 사람의 기록을 바꾸는 일은 관리자만 한다(대표 계정을 관리자가 지정·해제한다).
users.role 은 글자 열이라 표를 바꾸지 않는다. 예전 서버로 되돌리면 대표는 직원으로 보일 뿐이다.
"""
ADMIN, CEO, EMPLOYEE = 'admin', 'ceo', 'employee'
LABELS = {ADMIN: '관리자', CEO: '대표', EMPLOYEE: '직원'}
ASSIGNABLE = (CEO, EMPLOYEE)   # 직원 관리에서 바꿀 수 있는 역할(관리자 지정·해제는 화면에서 하지 않는다)


def role(user):
    return (user or {}).get('role') or EMPLOYEE


def is_admin(user):
    return role(user) == ADMIN


def sees_all(user):
    """모든 프로젝트·모든 직원의 보고와 현황을 볼 수 있는가(관리자·대표)."""
    return role(user) in (ADMIN, CEO)


def label(user):
    return LABELS.get(role(user), '직원')
