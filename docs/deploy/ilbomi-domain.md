# ilbomi.com 연결 (서버 nginx·Cloudflare 담당자용)

일봄은 `http://192.168.0.115:18765`(사내)와 `https://ilbomi.com`(회사 밖)으로 열려 있다. 예전 `ilbom.duckdns.org` 이름은 2026-12-08 16:33쯤 사라졌다.
`https://ilbomi.com`으로 열려면 서버 nginx에 아래 server 블록을 더하고 인증서를 받는다. 일봄 쪽 준비(앞단 머리글 믿기, 큰 파일 나눠 올리기, 대화 연결 유지 신호)는 끝나 있다.

## 지금 상태 (2026-12-08 확인)

- DNS: Cloudflare(네임서버 darl·monika.ns.cloudflare.com), `ilbomi.com`·`www.ilbomi.com` 프록시(주황 구름)로 회사 공인 IP까지 온다.
- 서버 nginx에 이 이름이 없어서 `https://ilbomi.com`은 443 기본 server(다른 서비스 `/user/login.do`)로 가고, `http://`는 nginx 기본 페이지가 열린다.

## nginx server 블록 (예: `/etc/nginx/sites-enabled/ilbomi.conf`)

```nginx
# ---------- 80: 인증서 확인 + https로 ----------
server {
    listen 80;
    listen [::]:80;
    server_name ilbomi.com www.ilbomi.com;
    location ^~ /.well-known/acme-challenge/ { root /var/www/ilbomi-acme; default_type text/plain; try_files $uri =404; }
    location / { return 301 https://ilbomi.com$request_uri; }
}

# ---------- 443: www → 맨 이름 ----------
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name www.ilbomi.com;
    ssl_certificate     /etc/letsencrypt/live/ilbomi.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/ilbomi.com/privkey.pem;
    return 301 https://ilbomi.com$request_uri;
}

# ---------- 443: 일봄 ----------
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ilbomi.com;
    ssl_certificate     /etc/letsencrypt/live/ilbomi.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/ilbomi.com/privkey.pem;

    location ^~ /.well-known/acme-challenge/ { root /var/www/ilbomi-acme; default_type text/plain; try_files $uri =404; }

    location / {
        proxy_pass http://192.168.0.115:18765;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        # conf.d/cloudflare-realip.conf 가 $remote_addr 를 실제 접속 주소(CF-Connecting-IP)로 바꿔 둔다.
        # 일봄은 192.168.0.115 에서 온 이 두 머리글만 믿는다(compose.yaml FORWARDED_ALLOW_IPS).
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Real-IP $remote_addr;

        # 큰 파일은 화면이 48MB씩 나눠 보낸다(Cloudflare 100MB 한도). 한 요청은 100MB를 넘지 않는다.
        client_max_body_size 100m;
        proxy_request_buffering off;
        # 대화 답은 조금씩 흘려 보낸다(application/x-ndjson, 15초마다 빈 신호).
        proxy_buffering off;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }
}
```

인증서(HTTP-01, g-eyeparking.kr과 같은 방식). 443 블록이 아직 없을 때 Cloudflare가 https로 확인 요청을 보내면 실패하므로,
먼저 80 블록만 넣고 받거나 Cloudflare의 「Always Use HTTPS」를 잠깐 끈다.

```sh
sudo mkdir -p /var/www/ilbomi-acme
sudo nginx -t && sudo systemctl reload nginx          # 80 블록만 넣은 상태
sudo certbot certonly --webroot -w /var/www/ilbomi-acme -d ilbomi.com -d www.ilbomi.com --deploy-hook "systemctl reload nginx"
# 443 블록까지 넣고
sudo nginx -t && sudo systemctl reload nginx
```

## Cloudflare 설정

- SSL/TLS: 인증서를 받은 뒤 **Full (strict)**.
- **Rocket Loader 끄기**, **Email Address Obfuscation 끄기**: 페이지에 스크립트를 끼워 넣는데 일봄은 CSP로 남의 스크립트를 막는다.
- **Bot Fight Mode 끄기** 또는 WAF 예외: 직원 PC의 연결 프로그램(브라우저가 아님)이 5초마다 `/api/automation/worker/poll`, `/api/mcp/*`, `/api/automation/worker/*`를 부른다. 막히면 「봄」 대화가 멈춘다.
- 캐시: 기본값이면 된다(`/api/*`는 `Cache-Control: no-store`, 정적 파일은 `?v=` 버전이 붙는다).

## 확인

```sh
curl -sI https://ilbomi.com/api/version            # 200, strict-transport-security 머리글이 있어야 한다
curl -s  https://ilbomi.com/api/version            # {"version":"…"}
```

로그인한 뒤 직원 관리의 「PC 연결」 칸 IP가 실제 접속 주소로 보이면 머리글이 제대로 넘어온 것이다(192.168.0.115로 보이면 X-Forwarded-For가 빠진 것).

## 끝나면 (일봄 쪽) — 2026-12-08 완료

1. `compose.yaml`의 `WEEKNOTE_PUBLIC_URL`을 `https://ilbomi.com`으로 바꿔 다시 배포한다. 대화 속 받기 링크·연결 프로그램 설치 파일이 이 주소를 쓴다.
2. 연결 프로그램은 설치할 때 받은 주소로 붙는다. 예전 주소(ilbom.duckdns.org)는 사라졌으므로 회사 밖 직원은 ilbomi.com에서 설치 파일을 새로 받아 다시 설치해야 한다(사내 주소로 설치한 PC는 그대로 된다).
3. 사내 직접 주소 `http://192.168.0.115:18765`는 그대로 둔다(아이디 찾기·비밀번호 재설정은 사내 주소에서만 된다).
