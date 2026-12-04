# 일봄 자료 사내 공유(Samba). 데비안 공식 samba 패키지만 쓴다. 공유는 읽기 전용이고 옵시디언 설정 폴더(.obsidian)만 쓸 수 있다.
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends samba && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10002 ilbom && useradd -M -s /usr/sbin/nologin -u 10002 -g ilbom ilbom
COPY smb.conf /etc/samba/smb.conf
EXPOSE 445
CMD ["smbd", "--foreground", "--no-process-group", "--debug-stdout"]
