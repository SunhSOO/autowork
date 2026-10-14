import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.db import initialize,connection
from server.security import hasher
from server.reports import now
path=Path(__file__).resolve().parents[1]/'data/weeknote.sqlite3'
initialize(path)
with connection(path) as c:
    if not c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        c.execute("INSERT INTO users(username,name,password,role,created) VALUES(?,?,?,'admin',?)",('admin','관리자',hasher.hash('admin'),now()))
        print('Initial administrator created. Existing accounts are never overwritten.')
    else: print('Administrator already exists; existing credentials preserved.')
