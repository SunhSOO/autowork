import sqlite3
from pathlib import Path
from contextlib import contextmanager

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL, name TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'employee', active INTEGER NOT NULL DEFAULT 1, must_change INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS connections(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, app TEXT, label TEXT, token TEXT UNIQUE, created TEXT, expires REAL, revoked INTEGER DEFAULT 0, last_seen TEXT);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, name TEXT, description TEXT, department TEXT, owner_name TEXT, start_date TEXT, end_date TEXT, deadline_day INTEGER, deadline_time TEXT, status TEXT DEFAULT 'active', guidelines TEXT, guideline_version INTEGER DEFAULT 1, created TEXT);
CREATE TABLE IF NOT EXISTS members(project_id INTEGER REFERENCES projects, user_id INTEGER REFERENCES users, PRIMARY KEY(project_id,user_id));
CREATE TABLE IF NOT EXISTS guidelines(project_id INTEGER, version INTEGER, content TEXT, created TEXT, PRIMARY KEY(project_id,version));
CREATE TABLE IF NOT EXISTS periods(project_id INTEGER, week TEXT, targets TEXT, closed INTEGER DEFAULT 0, PRIMARY KEY(project_id,week));
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects, user_id INTEGER REFERENCES users, week TEXT, state TEXT, version INTEGER, guideline_version INTEGER, sections TEXT, submitted TEXT, updated TEXT, reason TEXT DEFAULT '', submit_key TEXT, UNIQUE(project_id,user_id,week));
CREATE TABLE IF NOT EXISTS report_versions(report_id INTEGER, version INTEGER, sections TEXT, guideline_version INTEGER, submitted TEXT, PRIMARY KEY(report_id,version));
CREATE TABLE IF NOT EXISTS summaries(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects, week TEXT, number INTEGER, version INTEGER DEFAULT 1, state TEXT DEFAULT 'draft', sections TEXT, sources TEXT, targets TEXT, project_snapshot TEXT, created TEXT, updated TEXT, editor_id INTEGER, UNIQUE(project_id,week,number));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, user_id INTEGER, action TEXT, target TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS writing_requests(id TEXT PRIMARY KEY, user_id INTEGER REFERENCES users, project_id INTEGER REFERENCES projects, week TEXT NOT NULL, created TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS id_counters(entity TEXT PRIMARY KEY, last_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS recovery_requests(user_id INTEGER PRIMARY KEY REFERENCES users, requested TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS automation_workers(user_id INTEGER REFERENCES users, connection_id INTEGER, seen REAL, ready INTEGER, engines TEXT, models TEXT, notes TEXT, PRIMARY KEY(user_id,connection_id));
CREATE TABLE IF NOT EXISTS project_visibility(user_id INTEGER REFERENCES users, project_id INTEGER REFERENCES projects, week TEXT NOT NULL, visible INTEGER NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(user_id,project_id,week));
CREATE TABLE IF NOT EXISTS agent_teams(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, name TEXT NOT NULL, field TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, team_id INTEGER, lead INTEGER NOT NULL DEFAULT 0, name TEXT NOT NULL, role TEXT NOT NULL DEFAULT '', instructions TEXT NOT NULL DEFAULT '', can_write INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS agent_tasks(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, agent_id INTEGER, project TEXT, title TEXT, request TEXT, status TEXT NOT NULL, job_id TEXT, result TEXT, created REAL NOT NULL, updated REAL NOT NULL, origin TEXT, parent_id INTEGER, prompt TEXT);
CREATE TABLE IF NOT EXISTS app_secrets(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notice_seen(user_id INTEGER PRIMARY KEY, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS connector_reports(id INTEGER PRIMARY KEY, user_id INTEGER, connection_id INTEGER, created REAL NOT NULL, stage TEXT, ok INTEGER, text TEXT, os TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS automation_jobs(id TEXT PRIMARY KEY, user_id INTEGER REFERENCES users, project TEXT, message TEXT, session TEXT, resume INTEGER, status TEXT, connection_id INTEGER, created REAL, events TEXT DEFAULT '[]', system_prompt TEXT);
'''

def initialize(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(SCHEMA)
        # Additive, idempotent migration: never assign an invented team to existing users.
        for table, columns in {
            'connections': {'client_version': 'TEXT', 'install': 'TEXT', 'auto_update': 'INTEGER NOT NULL DEFAULT 1'},
            'projects': {'ilbom_project': 'TEXT'},
            'automation_jobs': {'agent_task_id': 'INTEGER', 'engine': "TEXT NOT NULL DEFAULT 'claude'", 'model': "TEXT NOT NULL DEFAULT ''", 'conversation': 'TEXT', 'effort': "TEXT NOT NULL DEFAULT ''"},
            'automation_workers': {'engines': 'TEXT', 'models': 'TEXT', 'notes': 'TEXT', 'ip': 'TEXT', 'version': 'TEXT'},
            'agents': {'engine': "TEXT NOT NULL DEFAULT 'claude'", 'model': "TEXT NOT NULL DEFAULT ''", 'effort': "TEXT NOT NULL DEFAULT ''"},
            'agent_tasks': {'engine': "TEXT NOT NULL DEFAULT 'claude'", 'model': "TEXT NOT NULL DEFAULT ''", 'effort': "TEXT NOT NULL DEFAULT ''"},
            'users': {'team': "TEXT NOT NULL DEFAULT ''", 'position': "TEXT NOT NULL DEFAULT ''", 'rank': "TEXT NOT NULL DEFAULT ''", 'pending': 'INTEGER NOT NULL DEFAULT 0'},
            'reports': {'author_snapshot': 'TEXT'},
            'report_versions': {'author_snapshot': 'TEXT'},
        }.items():
            existing={r[1] for r in c.execute(f'PRAGMA table_info({table})')}
            for name, definition in columns.items():
                if name not in existing:
                    c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
        # 2.24.2: automation_workers 가 계정마다 한 줄(user_id 기본 키)이면 PC 두 대가 서로 덮어써 「연결 안 됨」이 오락가락했다 → 연결마다 한 줄로 옮긴다(내용은 그대로).
        if [r[1] for r in c.execute('PRAGMA table_info(automation_workers)') if r[5]] == ['user_id']:
            c.execute('CREATE TABLE automation_workers_pc(user_id INTEGER REFERENCES users, connection_id INTEGER, seen REAL, ready INTEGER, engines TEXT, models TEXT, notes TEXT, ip TEXT, PRIMARY KEY(user_id,connection_id))')
            c.execute('INSERT OR IGNORE INTO automation_workers_pc SELECT user_id,connection_id,seen,ready,engines,models,notes,ip FROM automation_workers WHERE connection_id IS NOT NULL')
            c.execute('DROP TABLE automation_workers'); c.execute('ALTER TABLE automation_workers_pc RENAME TO automation_workers')
        # Keep deleted IDs retired so stale links cannot point at new records.
        for table in ('projects', 'reports', 'summaries'):
            maximum = c.execute(f'SELECT COALESCE(MAX(id),0) FROM {table}').fetchone()[0]
            c.execute('INSERT INTO id_counters VALUES(?,?) ON CONFLICT(entity) DO UPDATE SET last_id=MAX(last_id,excluded.last_id)', (table, maximum))


def next_id(c, entity):
    # Called inside the same BEGIN IMMEDIATE transaction as the insert.
    return c.execute('UPDATE id_counters SET last_id=last_id+1 WHERE entity=? RETURNING last_id', (entity,)).fetchone()[0]

@contextmanager
def connection(path):
    # One transaction per request; FastAPI's sequential dependency/endpoint calls
    # can be scheduled on different threadpool workers.
    c=sqlite3.connect(path, timeout=15, check_same_thread=False)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
