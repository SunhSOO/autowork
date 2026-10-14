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
'''

def initialize(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(SCHEMA)

@contextmanager
def connection(path):
    c=sqlite3.connect(path, timeout=15)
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
