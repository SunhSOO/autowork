#!/bin/sh
# 서버가 켜진 직후 사내 주소(공유기 DHCP)를 아직 받지 못했으면 주간보고 컨테이너는 포트를 열지 못해 시작에 실패하고,
# Docker는 시작에 실패한 컨테이너를 다시 시도하지 않는다. 2026-10-30 재부팅 때 랜이 4분 30초 늦게 연결되어 실제로 발생했다.
# 부팅 뒤 주소가 생길 때까지 지켜보다가 컨테이너를 다시 만든다. 시작에 실패한 컨테이너는 네트워크에서 떨어져 있어서
# docker start로 켜면 실행 중으로 보여도 포트가 열리지 않기 때문이다. 직접 중지한 컨테이너는 건드리지 않는다.
# 설치와 확인 방법: docs/docker-deployment.md "서버 재부팅"
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
dir=${1:-$(cd "$(dirname "$0")/.." && pwd)}   # compose.yaml이 있는 폴더
name=${2:-gailab-weekly-report-web-1}
limit=${3:-86400}   # 지켜보는 시간(초)
step=${4:-10}       # 확인 간격(초)

log() { echo "$(date '+%F %T') $name: $*"; }

# 컨테이너에 포트 게시가 설정되어 있는지, 그리고 지금 실제로 열려 있는지.
wants_ports() { [ -n "$(docker inspect -f '{{range .HostConfig.PortBindings}}{{range .}}x{{end}}{{end}}' "$name" 2>/dev/null)" ]; }
published() { [ -n "$(docker port "$name" 2>/dev/null)" ]; }

# 포트를 여는 호스트 주소가 모두 이 서버에 붙어 있는지.
addresses_ready() {
    for address in $(docker inspect -f '{{range .HostConfig.PortBindings}}{{range .}}{{.HostIp}} {{end}}{{end}}' "$name" 2>/dev/null); do
        case $address in 0.0.0.0|::) continue ;; esac
        ip -o addr show | grep -qF " $address/" || return 1
    done
}

deadline=$(( $(date +%s) + limit ))
idle=0; tries=0; waiting=
while [ "$(date +%s)" -lt "$deadline" ]; do
    # Docker가 아직 뜨지 않았으면 기다린다. Docker는 준비를 마치기 전에 부팅 때의 시작 시도를 끝낸다.
    if docker version -f '{{.Server.Version}}' >/dev/null 2>&1; then
        state=$(docker inspect -f '{{.State.Status}}|{{.State.Error}}' "$name" 2>/dev/null) || state='missing|'
        status=${state%%|*}; error=${state#*|}
        broken=
        case $status in
            running)
                if ! wants_ports || published; then
                    if [ "$tries" -gt 0 ]; then log "다시 만들어 정상으로 돌아왔습니다."; else log "정상 실행 중입니다."; fi
                    exit 0
                fi
                broken="실행 중이지만 포트가 열려 있지 않습니다" ;;
            exited|created)
                [ -n "$error" ] && broken="시작에 실패한 상태입니다($error)" ;;
        esac
        if [ -z "$broken" ]; then
            # 시작 오류 없이 멈춰 있거나(직접 중지) 컨테이너가 없으면 손대지 않는다. 확인 12번(기본 2분) 동안 그대로면 끝낸다.
            idle=$((idle + 1))
            if [ "$idle" -ge 12 ]; then log "실행 중이 아니지만 시작 오류가 없어 그대로 둡니다(상태: $status)."; exit 0; fi
        elif addresses_ready; then
            tries=$((tries + 1))
            if [ "$tries" -gt 10 ]; then log "10번 시도했지만 복구하지 못했습니다. $broken"; exit 1; fi
            [ "$tries" -eq 1 ] && log "$broken. 컨테이너를 다시 만듭니다."
            if ! output=$(cd "$dir" && docker compose up -d --force-recreate --no-build 2>&1); then
                log "다시 만들기 실패: $(echo "$output" | tail -n 1)"
                sleep $((step * 5))
            fi
        elif [ -z "$waiting" ]; then
            waiting=1; log "$broken. 서버 주소가 생길 때까지 기다립니다."
        fi
    fi
    sleep "$step"
done
log "${limit}초 동안 복구하지 못했습니다."
exit 1
