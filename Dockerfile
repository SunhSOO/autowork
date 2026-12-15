FROM node:22-bookworm-slim AS node
FROM python:3.12-slim-bookworm

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEEKNOTE_DB=/app/data/weeknote.sqlite3 \
    GAILAB_TOOLS_ROOT=/app/automation/tools \
    HOME=/tmp
WORKDIR /app
# 통합 현황 PDF에 쓰는 한글 글꼴 (나눔고딕)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum && rm -rf /var/lib/apt/lists/*
COPY requirements-lock.txt ./
RUN pip install --no-cache-dir -r requirements-lock.txt \
    && groupadd --gid 10001 reportapp \
    && useradd --uid 10001 --gid reportapp --no-create-home reportapp
COPY server ./server
COPY static ./static
COPY connectors ./connectors
# 표준용역체계 양식 86종 (양식함 내려받기·안내서)
COPY 표준용역체계_양식 ./표준용역체계_양식
COPY automation ./automation
RUN cd /app/automation/tools/kordoc && npm ci --omit=dev --omit=optional \
    && cd /app && PYTHONPATH=/app/automation python -c "from gailab_automation.integrations.codemap import install_archify; install_archify('/app/automation')"
COPY scripts/package.py ./scripts/package.py
RUN python scripts/package.py \
    && chmod -R a+rX server static connectors scripts downloads automation 표준용역체계_양식 \
    && mkdir -p /app/data \
    && chown 10001:10001 /app/data
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/me', timeout=3).read()"
# 3.3.0: 직원 메신저 실시간 연결(웹소켓). 전에는 쓰는 곳이 없어 none 이었다(docs/integration/messenger.md 4.3).
CMD ["python", "-m", "uvicorn", "server.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8765", "--ws", "websockets", "--proxy-headers"]
