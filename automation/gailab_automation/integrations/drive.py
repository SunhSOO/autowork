"""구글 드라이브 업로드 (OAuth 사용자 로그인 방식).

준비
  1. Google Cloud Console → 프로젝트 생성 → 'Google Drive API' 사용 설정
  2. OAuth 동의 화면 설정(테스트 사용자에 내 계정 추가)
  3. 사용자 인증 정보 → OAuth 클라이언트 ID → '데스크톱 앱' → JSON 다운로드 → credentials.json
  4. pip install google-api-python-client google-auth-oauthlib
  5. python -m gailab_automation drive-login   (브라우저 로그인 → token.json 생성)

개인 드라이브 → 회사 공유 드라이브로 바꿀 때는 config의 root_folder_id, shared_drive만 바꾸면 됩니다.
"""
from __future__ import annotations

import io
from pathlib import Path

from ..server import settings

# drive.file 범위는 '내가 직접 만든 폴더'에 접근하지 못해서, 테스트에는 전체 drive 범위를 씁니다.
# 전체 drive 범위: 앱이 만들지 않은 공유 폴더(팀 폴더)에도 읽고 쓰려면 필요하다. 좁은 범위(drive.file)는 직접 만든 파일만 보여 팀 공유에 쓸 수 없다.
SCOPES = ["https://www.googleapis.com/auth/drive"]

GFOLDER = "application/vnd.google-apps.folder"
# 구글 형식 파일은 그대로 내려받을 수 없어서 Office 형식으로 변환해서 받는다.
# 구글 형식 파일은 바로 내려받을 수 없어서 Office 형식으로 변환해 받는다. 예: 구글 문서 → .docx
EXPORTS = {
    "application/vnd.google-apps.document": (".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "application/vnd.google-apps.spreadsheet": (".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "application/vnd.google-apps.presentation": (".pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}


# 구글 드라이브 API 얇은 포장. 파일 올리기·가져오기(files/)와 볼트 동기화(vault_sync.py)가 같이 쓴다.
# 생성하는 순간 token.json 이 없으면 브라우저 로그인 창이 뜨므로, 자동 실행 경로에서는 core.drive_ready 로 먼저 확인한다.
class Drive:
    def __init__(self, cfg: dict):
        self.cfg = cfg["drive"]
        self.base = Path(cfg["_base"])
        self.root = self.cfg["root_folder_id"]
        if not self.root:
            raise SystemExit("config.yaml의 drive.root_folder_id를 설정하세요 (드라이브 폴더 URL 끝부분).")
        self.svc = self._service()

    # 저장된 토큰(token.json)으로 접속하고, 만료되면 갱신한다. 토큰이 없을 때만 로그인 창을 연다.
    def _service(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        token = settings.config_dir(self.base) / self.cfg.get("token", "token.json")
        creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                raise SystemExit('연결 설정에서 구글 연결 프로그램을 받아 본인 PC에서 로그인하세요.')
            token.write_text(creds.to_json())
        return build("drive", "v3", credentials=creds)

    @property
    def _all(self) -> dict:
        return {"supportsAllDrives": True}

    # root/<parts...> 폴더를 찾고 없으면 만든다. 예: folder(['정수장A', '01_수신원본']) → 폴더 ID
    # 공유 드라이브는 corpora=allDrives 가 있어야 목록에 보인다.
    def folder(self, parts: list[str]) -> str:
        """root/<parts...> 폴더 ID (없으면 생성)."""
        parent = self.root
        for name in parts:
            q = (f"name = '{name}' and '{parent}' in parents and "
                 "mimeType = 'application/vnd.google-apps.folder' and trashed = false")
            kw = {"includeItemsFromAllDrives": True, "corpora": "allDrives"} if self.cfg.get("shared_drive") else {}
            found = self.svc.files().list(q=q, fields="files(id)", **self._all, **kw).execute()["files"]
            if found:
                parent = found[0]["id"]
            else:
                meta = {"name": name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent]}
                parent = self.svc.files().create(body=meta, fields="id", **self._all).execute()["id"]
        return parent

    # ---------- 드라이브 → 이 컴퓨터 (읽기 전용) ----------
    # 목록 조회를 끝까지(페이지 넘김) 모아 돌려준다.
    def _list(self, q: str, fields: str) -> list[dict]:
        kw = {"includeItemsFromAllDrives": True, "corpora": "allDrives"} if self.cfg.get("shared_drive") else {}
        out, token = [], None
        while True:
            r = self.svc.files().list(q=q, fields=f"nextPageToken, files({fields})", pageSize=200,
                                      pageToken=token, **self._all, **kw).execute()
            out += r.get("files", [])
            token = r.get("nextPageToken")
            if not token:
                return out

    # folder 와 달리 없으면 만들지 않고 None (읽기 전용 경로에서 쓴다). 이름의 따옴표는 쿼리용으로 이스케이프.
    def find_folder(self, parts: list[str]) -> str | None:
        """root/<parts...> 폴더 ID. 없으면 None (folder()와 달리 새로 만들지 않음)."""
        parent = self.root
        for name in parts:
            safe = name.replace("\\", "\\\\").replace("'", "\\'")
            found = self._list(f"name = '{safe}' and '{parent}' in parents and "
                               f"mimeType = '{GFOLDER}' and trashed = false", "id")
            if not found:
                return None
            parent = found[0]["id"]
        return parent

    # 폴더 바로 아래 파일(하위 폴더 제외)과 크기·수정 시각. drive_pull 이 '로컬에 없는 파일'을 가릴 때 쓴다.
    def list_files(self, folder_id: str) -> list[dict]:
        """폴더 바로 아래의 파일 (하위 폴더 제외): id, name, mimeType, size, modifiedTime."""
        return self._list(f"'{folder_id}' in parents and mimeType != '{GFOLDER}' and trashed = false",
                          "id, name, mimeType, size, modifiedTime")

    # 파일 내용과 로컬에 저장할 확장자를 돌려준다 (구글 형식이면 변환본).
    def read_bytes(self, f: dict) -> tuple[bytes, str]:
        """파일 내용과 로컬에 저장할 확장자. 구글 문서·시트·슬라이드는 Word·엑셀·PPT로 변환해서 받음."""
        if f["mimeType"] in EXPORTS:
            ext, mime = EXPORTS[f["mimeType"]]
            return self.svc.files().export_media(fileId=f["id"], mimeType=mime).execute(), ext
        return self.svc.files().get_media(fileId=f["id"], **self._all).execute(), ""

    # ---------- 볼트 동기화용 (노트 올리기·고치기) ----------
    # --- 볼트 동기화용 --- 폴더 바로 아래의 파일·폴더. md5Checksum 으로 내용이 바뀌었는지 비교한다.
    def children(self, folder_id: str) -> list[dict]:
        """폴더 바로 아래의 파일·폴더: id, name, mimeType, md5Checksum."""
        return self._list(f"'{folder_id}' in parents and trashed = false", "id, name, mimeType, md5Checksum")

    # parent 아래 이름이 같은 하위 폴더 ID. create=False 면 없을 때 None (읽기 전용 조회).
    def sub_folder(self, parent_id: str, name: str, create: bool = False) -> str | None:
        for c in self.children(parent_id):
            if c["name"] == name and c["mimeType"] == GFOLDER:
                return c["id"]
        if not create:
            return None
        meta = {"name": name, "mimeType": GFOLDER, "parents": [parent_id]}
        return self.svc.files().create(body=meta, fields="id", **self._all).execute()["id"]

    def download(self, file_id: str) -> bytes:
        return self.svc.files().get_media(fileId=file_id, **self._all).execute()

    # 새 노트를 올린다. 돌려주는 md5Checksum 은 '올린 직후 상태'로 기억해 다음 비교에 쓴다.
    def create_file(self, parent_id: str, name: str, data: bytes) -> dict:
        from googleapiclient.http import MediaIoBaseUpload

        media = MediaIoBaseUpload(io.BytesIO(data), mimetype="text/markdown", resumable=False)
        return self.svc.files().create(body={"name": name, "parents": [parent_id]}, media_body=media,
                                       fields="id, md5Checksum", **self._all).execute()

    # 기존 노트의 내용만 갈아끼운다 (이전 내용은 드라이브가 '버전'으로 남겨 둔다 — 실수로 덮어쓴 경우 복구 단서).
    def update_file(self, file_id: str, data: bytes) -> dict:
        from googleapiclient.http import MediaIoBaseUpload

        media = MediaIoBaseUpload(io.BytesIO(data), mimetype="text/markdown", resumable=False)
        return self.svc.files().update(fileId=file_id, media_body=media, fields="id, md5Checksum", **self._all).execute()

    # 드라이브 휴지통으로 보낸다 (완전 삭제 아님 — 드라이브 웹의 휴지통에서 복구할 수 있다).
    def trash(self, file_id: str) -> None:
        self.svc.files().update(fileId=file_id, body={"trashed": True}, fields="id", **self._all).execute()

    # 파일을 root/<parts...> 에 올리고 웹 링크를 돌려준다 (노트에 링크로 남김).
    def upload_bytes(self, data: bytes, name: str, parts: list[str]) -> str:
        from googleapiclient.http import MediaIoBaseUpload

        media = MediaIoBaseUpload(io.BytesIO(data), mimetype="application/octet-stream", resumable=False)
        f = self.svc.files().create(body={"name": name, "parents": [self.folder(parts)]},
                                    media_body=media, fields="id, webViewLink", **self._all).execute()
        return f["webViewLink"]
