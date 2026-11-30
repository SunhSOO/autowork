import socket
import sqlite3
import threading
import time

import httpx
import uvicorn
from server.app import create_app


def test_requests_waiting_for_the_database_do_not_freeze_the_server(tmp_path):
    """2026-11-19 장애: 업무자동화 요청이 처리 루프에서 DB 잠금을 기다려 모든 요청이 멈췄다."""
    app = create_app(tmp_path / 'test.sqlite3')
    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); url = f'http://127.0.0.1:{sock.getsockname()[1]}'
    server = uvicorn.Server(uvicorn.Config(app, log_level='critical', ws='none'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True); thread.start()
    lock = sqlite3.connect(tmp_path / 'test.sqlite3', check_same_thread=False)
    waiting = []
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.02)
        headers = {'X-Requested-With': 'Weeknote', 'Authorization': 'Bearer nobody'}
        lock.execute('BEGIN IMMEDIATE')          # 다른 요청이 DB를 쓰고 있는 상황
        calls = [('POST', '/api/automation/worker/poll'), ('POST', '/api/automation/jobs'), ('GET', '/automation/api/state'),
                 ('POST', '/api/automation/google/start')]
        results = {}
        def call(method, path):
            results[path] = httpx.request(method, url + path, json={}, headers=headers, timeout=30).status_code
        for method, path in calls:
            waiting.append(threading.Thread(target=call, args=(method, path))); waiting[-1].start()
        time.sleep(.5)                           # 위 요청들이 잠금을 기다리는 중
        started = time.time()
        assert httpx.get(url + '/', timeout=5).status_code == 200      # DB가 필요 없는 요청은 바로 응답해야 한다
        assert time.time() - started < 2
        assert not results                       # 기다리던 요청은 아직 끝나지 않았다
        lock.rollback()
        for t in waiting: t.join(20)
        assert set(results) == {p for _, p in calls} and all(code in (401, 403) for code in results.values()), results
    finally:
        lock.close(); server.should_exit = True; thread.join(5); sock.close()
