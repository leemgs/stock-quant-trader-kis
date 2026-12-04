#!/usr/bin/env bash
# 호스트 레포 디렉터리가 삭제·재생성되면 bind mount(.:/app)가 사라진 inode를 계속
# 가리키게 되어, 컨테이너는 Up 상태인데 내부에서는 os.getcwd()부터 실패한다.
# docker-compose.yml의 healthcheck가 이 상태를 unhealthy로 표시하지만
# restart 정책(unless-stopped)은 unhealthy에 반응하지 않으므로, 여기서 감지해
# 컨테이너를 재생성한다. 끊긴 mount는 재생성해야 새 inode에 다시 연결된다.
set -uo pipefail

export PATH="/usr/local/bin:/usr/bin:/bin"

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="${QUANT_AUTOHEAL_LOG:-$HOME/.local/state/quant-autoheal.log}"

# "컨테이너명:compose 서비스명"
TARGETS=(
  "quant_bot:bot"
  "quant_dashboard:dashboard"
)

mkdir -p "$(dirname "$LOG")"
log() { printf '%s %s\n' "$(date '+%F %T')" "$*" >>"$LOG"; }

for target in "${TARGETS[@]}"; do
  container="${target%%:*}"
  service="${target##*:}"

  status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' \
    "$container" 2>/dev/null)" || {
    log "SKIP $container (컨테이너 없음)"
    continue
  }

  # healthcheck 미설정(빈 문자열), healthy, starting은 그대로 둔다.
  [ "$status" = "unhealthy" ] || continue

  log "DETECT $container unhealthy → 재생성 시도"
  if (cd "$PROJECT_DIR" && docker-compose up -d --no-build --force-recreate "$service") \
      >>"$LOG" 2>&1; then
    log "OK $container 재생성 완료"
  else
    log "FAIL $container 재생성 실패 (수동 확인 필요)"
  fi
done
