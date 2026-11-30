"""코드 → '아키텍처 구조'와 '핵심 흐름' (규칙 기반 정적 분석, AI 키가 있으면 설명만 보강).

아키텍처
  실행 진입점(엔트리) → 그 엔트리가 실제로 쓰는 파일(import 추적) → 외부 라이브러리·장치(역할별로 묶음)
  를 위→아래 층으로, 폴더를 영역(boundary)으로 묶습니다. 학습·예제·테스트·레거시 폴더는 뺍니다.
핵심 흐름
  엔트리의 실행 순서를 따라가며(Python AST) '누가 누구의 무엇을 호출하는지'를 시퀀스로 만듭니다.
  초기화 / 반복 루프 구간을 나눠 표시합니다. (Python 외 언어는 import 순서 기반의 간단한 흐름)
"""
from __future__ import annotations

import ast
import hashlib
import posixpath
import re
import sys
from collections import Counter, defaultdict

# 분석 결과 형식 버전. 노드·흐름의 구조를 바꾸면 올려서, 캐시된 옛 결과(codemap)를 쓰지 않고 다시 분석하게 한다.
VERSION = 2
# --- 그림이 너무 복잡해지지 않게 하는 상한들 --- 아키텍처에 그릴 코드 파일 수 (PR 비교 때는 must_keep 때문에 더 늘 수 있음).
MAX_LOCAL = 12      # 아키텍처에 그릴 코드 파일 수
MAX_ENTRIES = 3     # 아키텍처에 그릴 실행 진입점 수
MAX_PART = 8        # 흐름도 참여자 수
MAX_STEPS = 14      # 흐름도 메시지 수

# 분석에서 뺄 폴더 (테스트·예제·문서·옛 코드·외부 코드). 실제 동작 구조가 아니라 그림을 흐리기 때문. 폴더가 많이 빠져 보이면 여기를 확인.
EXCLUDE_DIRS = {"test", "tests", "testing", "spec", "specs", "__tests__", "e2e", "docs", "doc", "example", "examples",
                "sample", "samples", "study", "studies", "tutorial", "tutorials", "legacy", "old", "deprecated", "archive",
                "backup", "bench", "benchmark", "benchmarks", "notebooks", "playground", "sandbox", "scratch", "experiment",
                "experiments", "demo", "demos", "fixtures", "mock", "mocks", "migrations", "third_party", "thirdparty",
                "external", "extern", "deps", "egg-info"}
# 진입점 후보 이름에 이런 말이 들어 있으면(test, old, copy…) 감점해서 '진짜 실행 파일'이 뽑히게 한다.
ENTRY_PENALTY = {"test", "tests", "fix", "modify", "modified", "tmp", "temp", "old", "copy", "backup", "sample", "example",
                 "demo", "debug", "try", "check", "calib", "cali", "calibration", "bak", "new", "draft", "setup"}

# 외부 패키지를 '역할' 상자 하나로 묶는다 (패키지마다 상자를 만들면 그림이 너무 커짐). 새 라이브러리가 그림에 안 나오면 해당 역할 집합에 추가.
# 외부 라이브러리 → 역할 (numpy·math 같은 범용 도구는 그리지 않음)
EXT_ROLES = [
    ("hw", "하드웨어 드라이버", {"adafruit_servokit", "adafruit_motor", "adafruit_pca9685", "adafruit_motorkit", "board", "busio",
                           "digitalio", "smbus", "smbus2", "rpi", "jetson", "serial", "spidev", "gpiozero", "pigpio",
                           "pca9685", "mpu6050", "dynamixel_sdk", "pymodbus", "can", "usb", "hid", "pyrealsense2", "depthai",
                           "pyzed", "rtde_control", "rtde_receive", "urx", "xarm", "frankx", "franky", "pyfirmata",
                           "dr_init", "dsr_robot2", "pymycobot", "lerobot", "feetech", "scservo_sdk", "odrive", "can_bus"}),
    ("ros", "ROS 통신", {"rclpy", "rospy", "std_msgs", "geometry_msgs", "sensor_msgs", "nav_msgs", "tf2_ros", "tf",
                        "actionlib", "moveit_commander", "moveit", "rosbag", "cv_bridge", "builtin_interfaces",
                        "trajectory_msgs", "control_msgs", "visualization_msgs", "launch", "launch_ros", "message_filters",
                        "roslib", "rosbridge"}),
    ("sim", "시뮬레이터", {"pybullet", "pybullet_data", "mujoco", "mujoco_py", "gym", "gymnasium", "isaacgym", "omni",
                         "isaaclab", "isaacsim", "pydrake", "dm_control", "genesis", "pyrep", "webots", "habitat_sim"}),
    ("input", "사용자 입력", {"keyboard", "pynput", "pygame", "inputs", "evdev", "readchar", "curses", "getch", "approxeng"}),
    ("vision", "카메라·영상", {"cv2", "pil", "imageio", "skimage", "ultralytics", "mediapipe", "picamera", "picamera2",
                          "open3d", "pupil_apriltags", "apriltag"}),
    ("ml", "AI·학습", {"torch", "torchvision", "tensorflow", "keras", "jax", "flax", "sklearn", "stable_baselines3",
                     "sb3_contrib", "transformers", "onnxruntime", "tensorrt", "rsl_rl", "skrl", "rl_games", "wandb",
                     "tensorboard", "openai", "anthropic", "langchain", "langgraph", "llama_index", "diffusers"}),
    ("viz", "시각화·GUI", {"matplotlib", "plotly", "seaborn", "rerun", "vispy", "pyqtgraph", "tkinter", "pyqt5", "pyqt6",
                        "pyside6", "pyside2", "streamlit", "gradio", "dash", "kivy", "wx", "dearpygui",
                        "react", "react-dom", "vue", "svelte", "next", "nuxt", "@angular/core", "three", "chart.js",
                        "d3", "recharts", "@mui/material", "antd", "tailwindcss"}),
    ("web", "웹 서버·API", {"flask", "fastapi", "django", "uvicorn", "starlette", "aiohttp", "tornado", "requests", "httpx",
                         "websockets", "websocket", "socketio", "grpc", "paho", "zmq", "express", "koa", "fastify",
                         "@nestjs/core", "axios", "socket.io", "socket.io-client", "ws", "hono", "graphql", "urllib3"}),
    ("db", "데이터베이스·저장소", {"sqlalchemy", "psycopg2", "psycopg", "pymysql", "mysql", "redis", "pymongo", "sqlite3",
                             "peewee", "elasticsearch", "boto3", "h5py", "lmdb", "mongoose", "prisma", "@prisma/client",
                             "pg", "mysql2", "sequelize", "typeorm", "ioredis", "firebase", "firebase-admin", "supabase",
                             "@supabase/supabase-js"}),
]
# 역할 코드 → 화면에 보일 이름. 예: 'hw' → '하드웨어 드라이버'
ROLE_NAME = {k: n for k, n, _ in EXT_ROLES}
# 패키지 이름 → 역할 코드 (EXT_ROLES 를 뒤집은 조회표).
PKG_ROLE = {p: k for k, _, ps in EXT_ROLES for p in ps}

# 파일 이름·클래스 이름의 단어로 '이 파일이 하는 일'을 한 줄로 추정하는 규칙 (위에서부터 점수가 가장 높은 것).
# 예: 'gait_planner.py' → '보행 패턴'. AI 없이도 설명이 붙게 하는 장치.
DESC_RULES = [
    ({"gait", "trot", "trotting", "walk", "walking", "locomotion", "crawl"}, "보행 패턴"),
    ({"motion", "trajectory", "planner", "planning", "path", "waypoint"}, "동작·궤적 계획"),
    ({"kinematic", "kinematics", "ik", "fk", "inverse", "forward"}, "기구학 계산"),
    ({"servo", "servos", "motor", "motors", "actuator", "pca9685", "dynamixel", "gripper"}, "모터·서보 제어"),
    ({"controller", "control", "pid", "mpc"}, "제어기"),
    ({"imu", "gyro", "mpu", "mpu6050", "sensor", "sensors", "lidar", "encoder", "odom", "odometry"}, "센서 입력"),
    ({"camera", "vision", "detect", "detector", "detection", "yolo", "image", "perception", "segment"}, "영상 인식"),
    ({"keyboard", "kb", "key", "keys", "joystick", "joy", "gamepad", "input", "teleop"}, "사용자 입력"),
    ({"env", "envs", "environment", "sim", "simulation", "world", "scene", "gym"}, "시뮬레이션 환경"),
    ({"policy", "train", "trainer", "learn", "learning", "reward", "rl", "ppo", "sac", "agent"}, "학습·정책"),
    ({"robot", "spot", "arm", "quadruped", "manipulator", "spotmicro", "spotmicroai"}, "로봇 모델·상태"),
    ({"server", "api", "route", "routes", "router", "handler", "handlers", "endpoint", "endpoints", "controller",
      "views"}, "API·요청 처리"),
    ({"model", "models", "schema", "schemas", "entity", "entities", "db", "database", "repository", "store", "storage",
      "dao"}, "데이터·모델"),
    ({"config", "configs", "settings", "conf", "const", "constants", "params", "parameters"}, "설정값"),
    ({"node", "ros", "publisher", "subscriber", "topic", "bridge", "msg"}, "ROS 노드·통신"),
    ({"process", "multiprocess", "thread", "threads", "queue", "worker", "workers", "task", "tasks", "job", "jobs",
      "scheduler"}, "병렬·작업 처리"),
    ({"ui", "page", "pages", "component", "components", "screen", "widget", "display", "gui", "app", "view"}, "화면"),
    ({"service", "services", "manager", "core", "engine", "pipeline"}, "핵심 처리"),
    ({"util", "utils", "helper", "helpers", "common", "tools", "lib", "shared"}, "공통 도구"),
    ({"main", "start", "run", "launch", "cli", "index"}, "실행 스크립트"),
]
# 설명 → 상자 종류(Archify 의 type). 여기에 없으면 backend.
DESC_TYPE = {"데이터·모델": "database", "설정값": "database", "병렬·작업 처리": "messagebus", "ROS 노드·통신": "messagebus",
             "사용자 입력": "messagebus", "화면": "frontend"}

# 표준 라이브러리 이름 (외부 패키지로 오해하지 않기 위함).
STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {
    "os", "sys", "time", "math", "re", "json", "enum", "typing", "collections", "itertools", "functools", "datetime",
    "random", "multiprocessing", "threading", "subprocess", "pathlib", "logging", "argparse", "copy", "abc", "dataclasses",
    "struct", "socket", "queue", "signal", "traceback", "io", "glob", "shutil", "string", "csv", "pickle", "asyncio",
    "unittest", "platform", "contextlib", "operator", "statistics", "uuid", "hashlib", "base64", "zipfile", "tempfile"}
# if __name__ == '__main__': 가 있는 파일 = 실행 진입점 후보.
PY_ENTRY = re.compile(r"""^if\s+__name__\s*==\s*['"]__main__['"]""", re.M)
JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")
# JS/TS 의 외부 패키지 import. 예: "import x from 'react'" → 'react', "@mui/material/Button" → '@mui/material'
JS_PKG = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*|import\s+)['"]([^'"./][^'"]*)['"]""")


# 파일 경로 → 그림 요소 ID. 경로 일부 + 해시라서 같은 이름의 다른 폴더 파일과 겹치지 않는다.
def fid(path: str) -> str:
    x = re.sub(r"[^a-z0-9]+", "-", posixpath.splitext(path)[0].lower()).strip("-")[-40:]
    return "f-" + (x or "file") + "-" + hashlib.md5(path.encode()).hexdigest()[:4]


# 이름을 단어로 쪼갠다 (camelCase·snake_case). 예: 'GaitPlanner' → ['gait', 'planner']
def tokens(name: str) -> list[str]:
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return [t for t in re.split(r"[^a-zA-Z]+", name.lower()) if t]


# 분석에서 뺄 파일인가: 제외 폴더 아래, 숨김 폴더, 테스트/설정(setup.py)/__init__/타입 선언 파일.
def excluded(path: str) -> bool:
    parts = [p.lower() for p in path.split("/")[:-1]]
    if any(p in EXCLUDE_DIRS or p.endswith(".egg-info") or p.startswith(".") for p in parts):
        return True
    base = posixpath.basename(path).lower()
    return bool(re.match(r"(test_.*|.*_test\.\w+|.*\.(test|spec)\.\w+|conftest\.py|setup\.py|__init__\.py|.*\.d\.ts)$", base))


# 파일 이름 단어(가중치 2)와 클래스 이름 단어(가중치 1)를 DESC_RULES 와 견줘 가장 맞는 설명을 고른다. 맞는 게 없으면 ''.
def describe(stem: str, classes: list[str]) -> str:
    toks = tokens(stem)
    ctoks = [t for c in classes[:3] for t in tokens(c)]
    best, score = "", 0
    for words, label in DESC_RULES:
        s = sum(2 for t in toks if t in words or any(len(w) >= 4 and w in t for w in words)) + sum(1 for t in ctoks if t in words)
        if s > score:
            best, score = label, s
    return best


# 패키지 → 역할. 정확히 일치하지 않아도 접두사(adafruit_*, *_msgs, @scope/…)로 추정한다. 알 수 없으면 None (그리지 않음).
def ext_role(pkg: str) -> str | None:
    p = pkg.lower()
    if p in PKG_ROLE:
        return PKG_ROLE[p]
    for k in PKG_ROLE:  # adafruit_xxx, @scope/xxx 등
        if len(k) >= 5 and (p.startswith(k + "_") or p.startswith(k + "/") or p.startswith(k + ".")):
            return PKG_ROLE[k]
    if p.startswith("adafruit"):
        return "hw"
    if p.endswith("_msgs") or p.endswith("_srvs"):
        return "ros"
    return None


# ================= Python 분석 =================
# 파이썬 파일 하나의 분석 결과: 가져온 것(imports), 클래스·함수, 사용하는 로컬 파일(deps)·외부 역할(ext_used), 변수 값의 종류(env).
class PyMod:
    def __init__(self, path: str, text: str):
        self.path, self.text = path, text
        try:
            self.tree = ast.parse(text)
        except (SyntaxError, ValueError):
            self.tree = None
        self.imports: dict[str, tuple] = {}   # 별칭 → ("mod", 파일) | ("sym", 파일, 이름) | ("ext", 패키지)
        self.classes: dict[str, ast.ClassDef] = {}
        self.funcs: dict[str, ast.FunctionDef] = {}
        self.deps: dict[str, set] = defaultdict(set)  # 로컬 파일 → 가져온 이름
        self.ext_used: dict[str, set] = defaultdict(set)  # 역할 → 패키지
        self.main_block = None
        self.doc = ""
        self.loc = text.count("\n") + 1
        self.env: dict[str, tuple] = {}
        self.selfenv: dict[str, dict] = {}
        self.has_main = bool(PY_ENTRY.search(text))

    def body(self):
        return self.tree.body if self.tree else []


# 파이썬 파일 전체를 한꺼번에 분석한다. import 가 어느 파일을 가리키는지 풀고(find), 변수가 어떤 클래스의 인스턴스인지 추적(_env)해서
# 'a.run()' 같은 호출이 어느 파일의 무엇인지 알아낸다.
class PyProject:
    def __init__(self, files: dict[str, str]):
        self.files = files
        self.paths = set(files)
        self.index: dict[str, list[str]] = defaultdict(list)
        for p in files:
            if p.endswith(".py"):
                mod = p[:-3].replace("/", ".")
                if mod.endswith(".__init__"):
                    mod = mod[: -len(".__init__")]
                parts = mod.split(".")
                for i in range(len(parts)):
                    self.index[".".join(parts[i:])].append(p)
        self.mods = {p: PyMod(p, t) for p, t in files.items() if p.endswith(".py")}
        for m in self.mods.values():
            self._scan(m)
        for m in self.mods.values():
            self._env(m)

    # ---- import 해석 ----
    # import 이름 → 프로젝트 안의 파일 (파일, 일치한 이름 단계 수). 상대 import 는 폴더 기준, 절대 import 는 같은 폴더 → 상위 폴더 순서로 찾는다
    # (로봇 프로젝트에 흔한 sys.path.append 방식 때문). 프로젝트 밖(외부 패키지)이면 (None, 0).
    def find(self, frm: str, name: str, level: int = 0) -> tuple[str | None, int]:
        parts = name.split(".") if name else []
        if level:
            base = posixpath.dirname(frm)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            for k in range(len(parts), -1, -1):
                rel = "/".join([x for x in [base] + parts[:k] if x])
                for c in (rel + ".py", rel + "/__init__.py"):
                    if c in self.paths:
                        return c, k
            return None, 0
        d = posixpath.dirname(frm)
        while True:  # 로봇 프로젝트에 흔한 sys.path.append 방식: 같은 폴더 → 상위 폴더 순서로 찾음
            for k in range(len(parts), 0, -1):
                rel = "/".join(([d] if d else []) + parts[:k])
                for c in (rel + ".py", rel + "/__init__.py"):
                    if c in self.paths:
                        return c, k
            if not d:
                break
            d = posixpath.dirname(d)
        for k in range(len(parts), 0, -1):
            hits = self.index.get(".".join(parts[:k]))
            if hits:
                return sorted(hits, key=lambda h: (h.count("/"), len(h)))[0], k
        return None, 0

    # 파일 하나를 훑어 클래스·함수·import 를 기록한다. 문법 오류(파이썬 2 등)면 정규식으로 import 만 읽는다.
    def _scan(self, m: PyMod):
        if not m.tree:  # 파이썬2 등 파싱 실패 → import만 정규식으로
            for a, b in re.findall(r"^\s*(?:from\s+([.\w]+)\s+import|import\s+([\w.]+))", m.text, re.M):
                f, _ = self.find(m.path, (a or b).lstrip("."), len(a) - len(a.lstrip(".")) if a else 0)
                if f and f != m.path:
                    m.deps[f].add("import")
            return
        m.doc = (ast.get_docstring(m.tree) or "").strip().split("\n")[0][:60]
        for node in m.tree.body:
            if isinstance(node, ast.ClassDef):
                m.classes[node.name] = node
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                m.funcs[node.name] = node
            elif isinstance(node, ast.If) and _is_main_test(node.test):
                m.main_block = node
        for node in ast.walk(m.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    f, k = self.find(m.path, a.name)
                    alias = a.asname or a.name.split(".")[0]
                    if f and f != m.path:
                        m.imports[alias] = ("mod", f) if (a.asname or k == 1) else ("pkgpath", a.name)
                        m.deps[f].add(posixpath.splitext(posixpath.basename(f))[0])
                    elif f is None:
                        m.imports[alias] = ("ext", a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                modname = node.module or ""
                level = node.level or 0
                f, k = self.find(m.path, modname, level) if modname else (None, 0)
                full = bool(f) and k == len(modname.split("."))
                if modname and f and not full and not level:
                    f = None  # a.b.c 중 일부만 로컬과 이름이 같음 → 외부로 봄
                pkg_dir = None  # 'from 패키지 import 하위모듈' 확인용 폴더
                if full and f.endswith("/__init__.py"):
                    pkg_dir = posixpath.dirname(f)
                elif not modname and level:
                    pkg_dir = posixpath.dirname(m.path)
                    for _ in range(level - 1):
                        pkg_dir = posixpath.dirname(pkg_dir)
                for a in node.names:
                    alias = a.asname or a.name
                    sub = None
                    if pkg_dir is not None:
                        for c in (f"{pkg_dir}/{a.name}.py" if pkg_dir else f"{a.name}.py",
                                  f"{pkg_dir}/{a.name}/__init__.py" if pkg_dir else f"{a.name}/__init__.py"):
                            if c in self.paths:
                                sub = c
                                break
                    if sub and sub != m.path:
                        m.imports[alias] = ("mod", sub)
                        m.deps[sub].add(a.name)
                    elif full and f != m.path:
                        m.imports[alias] = ("sym", f, a.name)
                        m.deps[f].add(a.name)
                    elif not f and not level and modname:
                        m.imports[alias] = ("ext", modname.split(".")[0])
        # 실제로 쓰는 외부 패키지만 (주석 처리된 코드의 import는 무시)
        used = {n.id for n in ast.walk(m.tree) if isinstance(n, ast.Name)}
        for alias, t in m.imports.items():
            if t[0] == "ext" and alias in used:
                role = ext_role(t[1])
                if role:
                    m.ext_used[role].add(t[1])

    # ---- 변수 → 무엇의 인스턴스인지 ----
    # 식의 값 종류 추정: ('inst', 파일, 클래스) 인스턴스, ('ext', 패키지) 외부 객체, ('mod', 파일) 모듈 등. 호출 대상을 알아내는 핵심.
    def value_of(self, m: PyMod, e, cls: str | None = None, local: dict | None = None):
        if isinstance(e, ast.Name):
            if local and e.id in local:
                return local[e.id]
            if e.id in m.env:
                return m.env[e.id]
            t = m.imports.get(e.id)
            if t:
                if t[0] == "mod":
                    return ("mod", t[1])
                if t[0] == "ext":
                    return ("ext", t[1])
                if t[0] == "sym":
                    tm = self.mods.get(t[1])
                    if tm and t[2] in tm.classes:
                        return ("cls", t[1], t[2])
                    if tm and t[2] in tm.funcs:
                        return ("fn", t[1], t[2])
                    if tm and t[2] in tm.imports:  # 다시 내보낸 이름
                        return self.value_of(tm, ast.Name(id=t[2]))
                return None
            if e.id in m.classes:
                return ("cls", m.path, e.id)
            if e.id in m.funcs:
                return ("same", m.path, e.id)
            return None
        if isinstance(e, ast.Attribute):
            if isinstance(e.value, ast.Name) and e.value.id == "self" and cls:
                se = m.selfenv.get(cls, {})
                if e.attr in se:
                    return se[e.attr]
                cnode = m.classes.get(cls)
                if cnode and any(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == e.attr for x in cnode.body):
                    return ("selfmeth", m.path, cls, e.attr)
                return None
            b = self.value_of(m, e.value, cls, local)
            if not b:
                if isinstance(e.value, ast.Name) and m.imports.get(e.value.id, ("",))[0] == "pkgpath":
                    f, _ = self.find(m.path, m.imports[e.value.id][1] + "." + e.attr)
                    return ("mod", f) if f else None
                return None
            if b[0] == "mod":
                tm = self.mods.get(b[1])
                if not tm:
                    return None
                if e.attr in tm.classes:
                    return ("cls", b[1], e.attr)
                if e.attr in tm.funcs:
                    return ("fn", b[1], e.attr)
                if e.attr in tm.imports and tm.imports[e.attr][0] in ("mod", "sym"):
                    return self.value_of(tm, ast.Name(id=e.attr))
                return None
            if b[0] == "inst":
                tm = self.mods.get(b[1])
                cnode = tm.classes.get(b[2]) if tm else None
                if cnode and _has_method(cnode, e.attr):
                    return ("meth", b[1], b[2], e.attr)
                se = tm.selfenv.get(b[2], {}) if tm else {}
                return se.get(e.attr)
            if b[0] == "ext":
                return ("ext", b[1], e.attr)
            return None
        if isinstance(e, ast.Subscript):
            b = self.value_of(m, e.value, cls, local)
            return b if b and b[0] == "ext" else None
        if isinstance(e, ast.Call):
            b = self.value_of(m, e.func, cls, local)
            if b and b[0] == "cls":
                return ("inst", b[1], b[2])
            if b and b[0] == "ext":
                return ("ext", b[1])
            return None
        return None

    # 모듈 전역 변수와 self.xxx 대입에서 '이 이름은 어떤 클래스의 인스턴스'인지 미리 모아 둔다 (먼저 대입된 것이 우선).
    def _env(self, m: PyMod):
        if not m.tree:
            return
        assigns = sorted((n for n in ast.walk(m.tree) if isinstance(n, ast.Assign)), key=lambda n: (n.lineno, n.col_offset))
        for n in assigns:
            for t in n.targets:
                if isinstance(t, ast.Name):
                    v = self.value_of(m, n.value)
                    if v and v[0] in ("inst", "ext"):
                        m.env.setdefault(t.id, v)
        for cname, cnode in m.classes.items():
            se = m.selfenv.setdefault(cname, {})
            for fn in cnode.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for n in ast.walk(fn):
                    if isinstance(n, ast.Assign):
                        for t in n.targets:
                            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
                                v = self.value_of(m, n.value, cname)
                                if v and v[0] in ("inst", "ext"):
                                    se.setdefault(t.attr, v)


# if __name__ == '__main__': 조건인지.
def _is_main_test(test) -> bool:
    return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == "__name__"
            and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in test.comparators))


def _has_method(cnode: ast.ClassDef, name: str) -> bool:
    return any(isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == name for x in cnode.body)


# ================= 흐름 추적 (Python) =================
# 진입점 파일을 실행 순서대로 따라가며 '누가 누구의 무엇을 호출하는지'를 steps 로 기록한다 (핵심 흐름 다이어그램의 재료).
# 함수 안으로는 깊이 3까지, 클래스 메서드 안으로는 깊이 2까지만 들어가 그림이 폭발하지 않게 한다.
class Tracer:
    """엔트리 파일의 실행 순서를 따라가며 호출을 기록."""

    def __init__(self, proj: PyProject, entry: str, keep_files: set[str]):
        self.p, self.entry, self.keep = proj, entry, keep_files
        self.steps: list[dict] = []
        self.parts: dict[str, dict] = {}
        self.seen_fn: set = set()
        self.part("entry", entry, None)

    # 흐름도 참여자(상자)를 만든다. kind: entry 진입점 / cls 클래스 / mod 모듈 / 그 밖은 외부 역할. 같은 ID 는 한 번만.
    def part(self, kind: str, file: str | None, name: str | None, role: str | None = None) -> str:
        if kind == "entry":
            pid = "p-entry"
            info = {"label": posixpath.splitext(posixpath.basename(file))[0], "sub": "실행 진입점", "type": "frontend", "file": file}
        elif kind == "cls":
            pid = "p-" + fid(file)[2:] + "-" + re.sub(r"[^a-z0-9]", "", name.lower())[:16]
            info = {"label": name, "sub": posixpath.basename(file), "type": "backend", "file": file}
        elif kind == "mod":
            pid = "p-" + fid(file)[2:]
            info = {"label": posixpath.splitext(posixpath.basename(file))[0], "sub": posixpath.basename(file), "type": "backend", "file": file}
        else:
            pid = "p-x-" + role
            info = {"label": ROLE_NAME[role], "sub": "", "type": "external", "role": role, "pkgs": set()}
        if pid not in self.parts:
            self.parts[pid] = {"id": pid, **info}
        return pid

    # 호출 한 건 기록 (같은 호출은 중복 방지). loop=True 면 반복 루프(while/for) 안의 호출.
    def add(self, frm: str, to: str, label: str, loop: bool, note: str = ""):
        if frm == to:
            return
        s = {"from": frm, "to": to, "label": label, "loop": loop, "note": note}
        if any(x["from"] == frm and x["to"] == to and x["label"] == label and x["loop"] == loop for x in self.steps):
            return
        self.steps.append(s)

    # 진입점 실행 순서: 최상위 문장 → __main__ 블록, 그것이 없으면 main() 함수 안.
    def run(self):
        m = self.p.mods.get(self.entry)
        if not m or not m.tree:
            return
        top = [n for n in m.tree.body if not isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
               and n is not m.main_block]
        self.walk(m, top, None, "p-entry", False, 0, {})
        if m.main_block:
            self.walk(m, m.main_block.body, None, "p-entry", False, 0, {})
        elif "main" in m.funcs:
            self.inline(m, m.funcs["main"], None, "p-entry", False, 0)

    # 함수 본문을 호출 위치에서 펼쳐 따라간다. 같은 (파일, 클래스, 함수, 호출자)는 한 번만, 깊이는 3까지 (재귀·순환 방지).
    def inline(self, m: PyMod, fn, cls, caller, loop, depth):
        key = (m.path, cls, fn.name, caller)
        if key in self.seen_fn or depth > 3:
            return
        self.seen_fn.add(key)
        self.walk(m, fn.body, cls, caller, loop, depth, {})

    def walk(self, m: PyMod, stmts, cls, caller, loop, depth, local):
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)):
                continue
            if isinstance(st, (ast.While, ast.For, ast.AsyncFor)):
                self.exprs(m, [st.test] if isinstance(st, ast.While) else [st.iter], cls, caller, loop, depth, local)
                self.walk(m, st.body, cls, caller, True, depth, local)
                self.walk(m, st.orelse, cls, caller, loop, depth, local)
                continue
            if isinstance(st, ast.If):
                self.exprs(m, [st.test], cls, caller, loop, depth, local)
                self.walk(m, st.body, cls, caller, loop, depth, local)
                self.walk(m, st.orelse, cls, caller, loop, depth, local)
                continue
            if isinstance(st, (ast.With, ast.AsyncWith)):
                self.exprs(m, [i.context_expr for i in st.items], cls, caller, loop, depth, local)
                self.walk(m, st.body, cls, caller, loop, depth, local)
                continue
            if isinstance(st, ast.Try):
                self.walk(m, st.body, cls, caller, loop, depth, local)
                for h in st.handlers:
                    self.walk(m, h.body, cls, caller, loop, depth, local)
                self.walk(m, st.finalbody, cls, caller, loop, depth, local)
                continue
            if isinstance(st, ast.Assign):  # 외부 장치 객체에 값 쓰기: self.kit.servo[0].angle = x
                for t in st.targets:
                    if isinstance(t, ast.Attribute):
                        v = self.p.value_of(m, t.value, cls, local)
                        if v and v[0] == "ext":
                            self.ext_step(caller, v[1], f"{t.attr} 설정", loop)
                    if isinstance(t, ast.Name):
                        v = self.p.value_of(m, st.value, cls, local)
                        if v and v[0] in ("inst", "ext"):
                            local[t.id] = v
            self.exprs(m, [st], cls, caller, loop, depth, local)

    def exprs(self, m, nodes, cls, caller, loop, depth, local):
        calls = [n for root in nodes for n in ast.walk(root) if isinstance(n, ast.Call)]
        calls.sort(key=lambda n: (getattr(n, "end_lineno", n.lineno), getattr(n, "end_col_offset", n.col_offset)))
        for c in calls:
            self.call(m, c, cls, caller, loop, depth, local)

    # 외부 라이브러리 호출은 역할 상자 하나로 모은다 (역할을 모르는 패키지는 그리지 않음).
    def ext_step(self, caller, pkg, label, loop):
        role = ext_role(pkg)
        if not role:
            return
        pid = self.part("ext", None, None, role)
        self.parts[pid]["pkgs"].add(pkg)
        self.add(caller, pid, label, loop)

    # 호출 한 건을 해석한다 (value_of 가 알아낸 대상의 종류별로):
    #   Process/Thread/Timer(target=...) → '메서드() · 별도 프로세스'
    #   같은 파일의 함수·self 메서드 → 안으로 들어가 따라감 (inline)
    #   다른 파일의 클래스 → '생성' (반복문 안에서는 생략), 인스턴스 메서드 → '메서드()', 함수 → '함수()'
    #   외부 라이브러리 → 역할 상자 한 줄 (ext_step)
    def call(self, m: PyMod, c: ast.Call, cls, caller, loop, depth, local):
        t = self.p.value_of(m, c.func, cls, local)
        # Process(target=obj.method) / Thread(target=...) → 병렬 실행
        par = isinstance(c.func, (ast.Name, ast.Attribute)) and (getattr(c.func, "id", None) or getattr(c.func, "attr", "")) in ("Process", "Thread", "Timer")
        if par:
            for kw in c.keywords:
                if kw.arg == "target":
                    tv = self.p.value_of(m, kw.value, cls, local)
                    if tv and tv[0] == "meth":
                        pid = self.part("cls", tv[1], tv[2])
                        self.add(caller, pid, f"{tv[3]}() · 별도 프로세스", loop)
                        self.deeper(tv[1], tv[2], tv[3], pid, True, depth)
                    elif tv and tv[0] == "fn":
                        pid = self.part("mod", tv[1], None)
                        self.add(caller, pid, f"{tv[2]}() · 별도 프로세스", loop)
            return
        if not t:
            return
        kind = t[0]
        if kind == "same":
            fn = self.p.mods[t[1]].funcs.get(t[2])
            if fn:
                self.inline(self.p.mods[t[1]], fn, None, caller, loop, depth + 1)
        elif kind == "selfmeth":
            cnode = m.classes.get(t[2])
            fn = next((x for x in cnode.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == t[3]), None) if cnode else None
            if fn:
                self.inline(m, fn, t[2], caller, loop, depth + 1)
        elif kind == "cls":
            if t[1] == m.path or t[1] not in self.keep:
                return
            pid = self.part("cls", t[1], t[2])
            if not loop:
                self.add(caller, pid, "생성", loop)
        elif kind == "meth":
            if t[1] not in self.keep:
                return
            pid = self.part("cls", t[1], t[2])
            self.add(caller, pid, f"{t[3]}()", loop)
            self.deeper(t[1], t[2], t[3], pid, loop, depth)
        elif kind == "fn":
            if t[1] not in self.keep or t[1] == m.path:
                return
            pid = self.part("mod", t[1], None)
            self.add(caller, pid, f"{t[2]}()", loop)
            tm = self.p.mods[t[1]]
            if depth < 2 and t[2] in tm.funcs:
                self.inline(tm, tm.funcs[t[2]], None, pid, loop, depth + 1)
        elif kind == "ext":
            label = (t[2] + "()") if len(t) > 2 else "호출"
            self.ext_step(caller, t[1], label, loop)

    # 호출된 클래스 메서드 안으로 한 단계 더 들어간다 (깊이 2 까지).
    def deeper(self, file, cls, meth, pid, loop, depth):
        if depth >= 2:
            return
        tm = self.p.mods.get(file)
        cnode = tm.classes.get(cls) if tm else None
        fn = next((x for x in cnode.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == meth), None) if cnode else None
        if fn:
            self.inline(tm, fn, cls, pid, loop, depth + 1)


# ================= 공통 (언어 무관) 그래프 =================
# Python 외 언어(JS/TS·Java·Go 등)의 의존·진입점을 정규식으로 추정한다. 파이썬만큼 정확하지 않고 import 순서 기반의 단순 흐름만 만든다.
def _generic_graph(files: dict[str, str]):
    """Python 외 파일: 기존 Resolver로 로컬 의존, 정규식으로 외부 패키지·엔트리 추정."""
    from .codemap import Resolver
    res = Resolver(list(files), files)
    deps: dict[str, set] = defaultdict(set)
    ext: dict[str, dict] = defaultdict(lambda: defaultdict(set))
    mains = set()
    for p, text in files.items():
        if p.endswith(".py"):
            continue
        for t in res.targets(p, text):
            if t in files and t != p:
                deps[p].add(t)
            elif t.endswith("/_"):  # java/go 패키지 → 그 폴더의 첫 파일
                d = t[:-2]
                hit = next((f for f in sorted(files) if posixpath.dirname(f) == d), None)
                if hit and hit != p:
                    deps[p].add(hit)
        if p.endswith(JS_EXT):
            for spec in JS_PKG.findall(text):
                pkg = "/".join(spec.split("/")[:2]) if spec.startswith("@") else spec.split("/")[0]
                role = ext_role(pkg)
                if role:
                    ext[p][role].add(pkg)
        stem = posixpath.splitext(posixpath.basename(p))[0].lower()
        if (re.search(r"static\s+void\s+main\s*\(", text) or re.search(r"^func\s+main\s*\(", text, re.M)
                or re.search(r"^\s*int\s+main\s*\(", text, re.M) or re.search(r"^fn\s+main\s*\(", text, re.M)
                or (p.endswith(JS_EXT) and (stem in ("main", "index", "app", "server", "cli", "start")
                                            or text.startswith("#!") or "/bin/" in "/" + p))):
            mains.add(p)
    return deps, ext, mains


# ================= 분석 =================
# 코드 파일 목록 {경로: 내용} → 아키텍처(노드·연결선·층)와 핵심 흐름. 순서: 진입점 고르기 → 쓰는 파일 따라가기(import 추적) → 상한에 맞춰 줄이기
# → 노드·연결선 만들기 → 층 배정 → 진입점별 흐름 추적.
# 이 함수가 규칙으로만 동작하므로 같은 입력은 항상 같은 결과다 (AI 설명은 codemap.enrich 에서 덧붙임).
def analyze(files: dict[str, str], must_keep: set | None = None, entry_hint: set | None = None, max_part: int = MAX_PART) -> dict:
    """must_keep: 꼭 남길 파일(PR 비교 때 main에 있던 파일), entry_hint: 진입점 후보 제한(main 진입점 + PR이 고친 파일)"""
    files = {p: t for p, t in files.items() if posixpath.splitext(p)[1].lower() in
             {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".java", ".kt", ".go", ".cs",
              ".cpp", ".cc", ".c", ".h", ".hpp", ".rs", ".rb", ".php", ".swift", ".dart", ".scala"}}
    proj = PyProject({p: t for p, t in files.items() if p.endswith(".py")})
    gdeps, gext, gmains = _generic_graph(files)

    deps: dict[str, dict[str, set]] = defaultdict(dict)   # 파일 → {대상 파일: 이름들}
    ext: dict[str, dict[str, set]] = {}                    # 파일 → {역할: 패키지}
    info: dict[str, dict] = {}
    for p in files:
        if p.endswith(".py"):
            m = proj.mods[p]
            deps[p] = {f: set(n) for f, n in m.deps.items() if f in files}
            ext[p] = {r: set(v) for r, v in m.ext_used.items()}
            info[p] = {"classes": list(m.classes)[:4], "doc": m.doc, "main": m.has_main, "loc": m.loc}
        else:
            deps[p] = {f: {posixpath.splitext(posixpath.basename(f))[0]} for f in gdeps.get(p, ())}
            ext[p] = {r: set(v) for r, v in gext.get(p, {}).items()}
            info[p] = {"classes": re.findall(r"^\s*(?:export\s+)?(?:default\s+)?(?:public\s+)?(?:abstract\s+)?class\s+(\w+)", files[p], re.M)[:4],
                       "doc": "", "main": p in gmains, "loc": files[p].count("\n") + 1}
    imported_by: dict[str, set] = defaultdict(set)
    for a, ds in deps.items():
        for b in ds:
            imported_by[b].add(a)

    # start 가 (직간접으로) 가져다 쓰는 파일들을 가까운 순서로. 제외 파일은 건너뛴다.
    def reach(start: str, allow_excluded=False) -> list[str]:
        seen, order, stack = {start}, [], [start]
        while stack:
            x = stack.pop(0)
            for y in sorted(deps.get(x, {})):
                if y not in seen and (allow_excluded or not excluded(y)):
                    seen.add(y)
                    order.append(y)
                    stack.append(y)
        return order

    # 점수 = 쓰는 파일 수×10 + 외부 역할 수×4 − 이름 감점×60 (+main/app/server/run 이름 가산). 다른 코드가 import 하는 파일은 진입점이 아니라 제외.
    # ---- 실행 진입점 고르기 ----
    cands = []
    for p, i in info.items():
        if not i["main"] or excluded(p) or (entry_hint is not None and p not in entry_hint):
            continue
        if any(not excluded(q) for q in imported_by.get(p, ())):  # 다른 코드가 가져다 쓰는 파일(자체 테스트용 main)은 제외
            continue
        r = reach(p)
        stem = posixpath.splitext(posixpath.basename(p))[0]
        pen = sum(1 for t in tokens(stem) if t in ENTRY_PENALTY) + (1 if re.search(r"\d$", stem) else 0)
        roles = set(ext.get(p, {}))
        for x in r:
            roles |= set(ext.get(x, {}))
        score = len(r) * 10 + len(roles) * 4 - pen * 60 + (5 if stem.lower() in ("main", "app", "server", "run") else 0)
        cands.append((score, p, r, pen))
    cands.sort(key=lambda x: (-x[0], x[1]))
    useful = [c for c in cands if c[2] and not c[3]] or [c for c in cands if c[2]] or cands[:1]
    entries = useful[:MAX_ENTRIES]
    other_entries = [c[1] for c in cands if c not in entries]

    keep: list[str] = []
    for _, p, r, _pen in entries:
        for x in [p] + r:
            if x not in keep:
                keep.append(x)
    if not entries:  # 진입점을 못 찾음(라이브러리 등) → 많이 쓰이는 파일 중심
        pool = [p for p in files if not excluded(p)]
        pool.sort(key=lambda p: (-len([q for q in imported_by.get(p, ()) if not excluded(q)]), -len(deps.get(p, {})), p))
        keep = pool[:MAX_LOCAL]
    dropped = 0
    cap = MAX_LOCAL
    if must_keep:
        cap = max(MAX_LOCAL, len(must_keep & set(keep)) + len([p for p in keep if p not in must_keep]))
    if len(keep) > cap:
        ent = {c[1] for c in entries}
        rank = sorted((p for p in keep if p not in ent),
                      key=lambda p: (not (must_keep and p in must_keep), -len(imported_by.get(p, set()) & set(keep)), keep.index(p)))
        stay = ent | set(rank[: cap - len(ent)])
        dropped = len(keep) - len(stay)
        keep = [p for p in keep if p in stay]
    keepset = set(keep)

    # ---- 노드 ----
    nodes: dict[str, dict] = {}
    entry_files = [c[1] for c in entries]
    for p in keep:
        i = info[p]
        stem = posixpath.splitext(posixpath.basename(p))[0]
        desc = describe(stem, i["classes"])
        roles = set(ext.get(p, {}))
        if p in entry_files:
            rr = set(roles)
            for x in reach(p):
                rr |= set(ext.get(x, {}))
            mode = "실제 로봇" if "hw" in rr else "시뮬레이션" if "sim" in rr else "ROS" if "ros" in rr else "서버" if "web" in rr else ""
            base = desc if desc and desc != "실행 스크립트" else ""
            desc = " · ".join([x for x in (base, mode) if x]) or "실행 스크립트"
            typ = "frontend"
        else:
            typ = DESC_TYPE.get(desc, "backend")
            if not desc:
                desc = i["doc"][:18] if i["doc"] and len(i["doc"]) <= 30 else ""
        folder = posixpath.dirname(p) or "(루트)"
        nodes[fid(p)] = {"id": fid(p), "kind": "entry" if p in entry_files else "local", "file": p, "label": stem,
                         "desc": desc, "classes": i["classes"], "folder": folder, "type": typ}
    # 외부(역할별 1개)
    roles_used: dict[str, set] = defaultdict(set)
    ext_edges = []
    for p in keep:
        for role, pkgs in ext.get(p, {}).items():
            roles_used[role] |= pkgs
            ext_edges.append((fid(p), "x-" + role))
    for role, pkgs in roles_used.items():
        nodes["x-" + role] = {"id": "x-" + role, "kind": "ext", "label": ROLE_NAME[role], "role": role,
                              "desc": " · ".join(sorted(pkgs)[:3]), "pkgs": sorted(pkgs), "type": "external"}
    # 연결선 (라벨 = 가져다 쓰는 클래스·함수 이름)
    edges = []
    for a in keep:
        for b, names in deps.get(a, {}).items():
            if b in keepset and b != a:
                nm = sorted(names - {"import"}, key=lambda n: (not n[:1].isupper(), n))
                edges.append([fid(a), fid(b), ", ".join(nm[:2]) + (" 외" if len(nm) > 2 else "")])
    seen_e = set()
    for a, b in ext_edges:
        if (a, b) not in seen_e:
            seen_e.add((a, b))
            edges.append([a, b, ""])

    # 층 = 진입점은 0, 나머지는 진입점에서의 import 깊이 (최대 3), 외부 역할은 맨 아래(99). 순환이 있어도 끝나도록 반복 횟수를 제한.
    # ---- 층(위→아래): 엔트리 0, 그다음 import 깊이(최장 경로), 외부는 맨 아래 ----
    depth = {fid(p): 0 for p in entry_files}
    if not entry_files:
        for p in keep:
            if not (imported_by.get(p, set()) & keepset):
                depth[fid(p)] = 0
    loc_edges = [(a, b) for a, b, _ in edges if not b.startswith("x-")]
    for _ in range(len(keep) + 1):
        changed = False
        for a, b in loc_edges:
            if a in depth and nodes[b]["kind"] != "entry":
                d = min(depth[a] + 1, 3)
                if depth.get(b, -1) < d:
                    depth[b] = d
                    changed = True
        if not changed:
            break
    for k, n in nodes.items():
        if n["kind"] != "ext" and k not in depth:
            depth[k] = 1
    for k, n in nodes.items():
        if n["kind"] == "ext":
            depth[k] = 99

    # ---- 핵심 흐름 ----
    flows = []
    for p in entry_files:
        if p.endswith(".py"):
            tr = Tracer(proj, p, keepset | {p})
            tr.run()
            flows.append(_finish_flow(p, tr.parts, tr.steps, max_part))
        else:
            flows.append(_import_flow(p, deps, keepset, ext, max_part))
    return {"version": VERSION, "nodes": nodes, "edges": edges, "depth": depth, "entries": entry_files,
            "other_entries": other_entries[:20], "dropped": dropped,
            "excluded": len([p for p in files if excluded(p)]), "total": len(files), "flows": flows}


# Tracer 가 모은 호출을 읽기 좋게 다듬는다: 연속된 같은 상대 호출 병합 → 의미 없는 '생성' 생략 → 참여자 수 제한 → 초기화/반복 단계 수 제한.
# 예: 'update, draw, flush' 연속 호출 → 'update 외 2'
def _finish_flow(entry: str, parts: dict, steps: list[dict], max_part: int = MAX_PART) -> dict:
    # 같은 상대에게 연달아 보내는 호출은 하나로 묶기
    merged = []
    for s in steps:
        last = merged[-1] if merged else None
        if s["to"].startswith("p-x-"):  # 외부 라이브러리 호출은 같은 구간에서 한 줄로
            prev = next((x for x in merged if x["from"] == s["from"] and x["to"] == s["to"] and x["loop"] == s["loop"]), None)
            if prev:
                prev["labels"].append(s["label"])
                continue
        if last and last["from"] == s["from"] and last["to"] == s["to"] and last["loop"] == s["loop"] and "생성" not in (s["label"], last["labels"][0]):
            last["labels"].append(s["label"])
        else:
            merged.append({**s, "labels": [s["label"]]})
    # '생성'만 있는 참여자가 다른 호출도 받으면 '생성'은 생략 (초기화 잡음 줄이기)
    busy = {s["to"] for s in merged if s["labels"][0] != "생성"}
    merged = [s for s in merged if not (s["labels"][0] == "생성" and s["to"] in busy)]
    # 참여자 수 제한 (실제 호출이 적은 쪽부터 뺌)
    cnt = Counter()
    for s in merged:
        w = 0.1 if s["labels"][0] == "생성" else 1
        cnt[s["from"]] += w
        cnt[s["to"]] += w
    order = ["p-entry"] + [p for p in dict.fromkeys(x for s in merged for x in (s["from"], s["to"])) if p != "p-entry"]
    if len(order) > max_part:
        keep = set(["p-entry"] + sorted(order[1:], key=lambda p: (-cnt[p], order.index(p)))[: max_part - 1])
        order = [p for p in order if p in keep]
        merged = [s for s in merged if s["from"] in keep and s["to"] in keep]
    # 초기화 단계가 너무 많으면 줄이고, 반복 루프는 최대한 남김
    init = [s for s in merged if not s["loop"]]
    loop = [s for s in merged if s["loop"]]
    max_steps = MAX_STEPS + (max_part - MAX_PART) * 2
    if len(init) + len(loop) > max_steps:
        room = max(3, max_steps - len(loop))
        init = init[:room]
        loop = loop[: max_steps - len(init)]
    out_steps = []
    for s in init + loop:
        labels = s["labels"]
        text = labels[0] if len(labels) == 1 else f"{labels[0]} 외 {len(labels) - 1}"
        out_steps.append({"from": s["from"], "to": s["to"], "label": text, "all": labels, "loop": s["loop"], "note": s.get("note", "")})
    used = {x for s in out_steps for x in (s["from"], s["to"])} | {"p-entry"}
    plist = []
    for pid in order:
        if pid in used:
            p = dict(parts[pid])
            if "pkgs" in p:
                p["pkgs"] = sorted(p["pkgs"])
                p["sub"] = " · ".join(p["pkgs"][:2])
            plist.append(p)
    stem = posixpath.splitext(posixpath.basename(entry))[0]
    return {"entry": entry, "title": stem, "participants": plist, "steps": out_steps}


# 파이썬 외 언어용 단순 흐름: 진입점에서 import 를 너비 우선으로 따라가 '사용' 화살표를 만든다.
def _import_flow(entry: str, deps: dict, keepset: set, ext: dict, max_part: int = MAX_PART) -> dict:
    parts = {"p-entry": {"id": "p-entry", "label": posixpath.splitext(posixpath.basename(entry))[0], "sub": "실행 진입점",
                         "type": "frontend", "file": entry}}
    steps = []
    frontier = [(entry, "p-entry")]
    seen = {entry}
    while frontier and len(steps) < MAX_STEPS:
        f, pid = frontier.pop(0)
        for t in sorted(deps.get(f, {})):
            if t in keepset and t not in seen:
                seen.add(t)
                tid = "p-" + fid(t)[2:]
                parts[tid] = {"id": tid, "label": posixpath.splitext(posixpath.basename(t))[0], "sub": posixpath.basename(t),
                              "type": "backend", "file": t}
                names = sorted(deps[f][t])
                steps.append({"from": pid, "to": tid, "label": ", ".join(names[:2]) or "사용", "loop": False})
                frontier.append((t, tid))
        for role, pkgs in ext.get(f, {}).items():
            xid = "p-x-" + role
            parts.setdefault(xid, {"id": xid, "label": ROLE_NAME[role], "sub": " · ".join(sorted(pkgs)[:2]), "type": "external", "pkgs": set()})
            steps.append({"from": pid, "to": xid, "label": sorted(pkgs)[0], "loop": False})
    return _finish_flow(entry, parts, steps, max_part)
