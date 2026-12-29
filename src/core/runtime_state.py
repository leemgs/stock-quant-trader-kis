"""재시작에도 살아남아야 하는 봇 상태 저장과 멈춤 감지(heartbeat·watchdog).

1) 리스크 상태 저장 (save_risk_state / load_risk_state)
   일일 손실 한도·연속 손실 정지·손절 쿨다운·당일 거래 종목은 메모리에만 있어서
   Docker가 죽은 봇을 다시 띄우면 모두 초기화되었다. 상태가 바뀔 때마다 JSON 파일에
   원자적으로 저장하고, 시작할 때 같은 날짜(KST)이면 복원한다.

2) Heartbeat + Watchdog
   손절·익절은 메인 루프가 시세를 보며 시장가로 내는 방식이라, 루프가 네트워크 대기
   등으로 멈추면 손절도 멈춘다. 메인 루프가 beat()를 호출하고, 별도 스레드가 마지막
   beat가 timeout을 넘기면 프로세스를 종료한다. docker-compose의 restart 정책이
   봇을 다시 띄우고, 위 1)로 리스크 상태가 이어진다. heartbeat 파일은 docker
   healthcheck가 확인한다.
"""

import json
import logging
import os
import threading
import time
from typing import Callable, Iterable, Optional, Tuple

STATE_VERSION = 1


def default_state_path(is_virtual: bool) -> str:
    env = os.getenv('RISK_STATE_FILE', '').strip()
    if env:
        return env
    return "data/risk_state_mock.json" if is_virtual else "data/risk_state_real.json"


def _atomic_write_json(path: str, data: dict) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def save_risk_state(path: str, day: str, guard, traded_today: Iterable[str],
                    unknown_orders: Optional[dict] = None) -> bool:
    """리스크 가드와 당일 거래 종목을 저장한다. 실패해도 매매는 멈추지 않는다."""
    try:
        data = {
            "version": STATE_VERSION,
            "day": day,
            "saved_at": time.time(),
            "guard": guard.to_dict(),
            "traded_today": sorted(set(traded_today)),
            "unknown_orders": dict(unknown_orders or {}),
        }
        _atomic_write_json(path, data)
        return True
    except Exception as e:  # noqa: BLE001
        logging.error(f"❌ [리스크 상태] 저장 실패({path}): {e}")
        return False


def load_risk_state(path: str, day: str, guard, now_epoch: Optional[float] = None
                    ) -> Tuple[bool, set, dict]:
    """저장된 상태를 복원한다.

    반환: (당일 상태 복원 여부, 당일 거래 종목 set, 접수 불명 주문 dict)
    - 종목 쿨다운은 날짜와 무관하게, 아직 끝나지 않은 것만 복원한다.
    - 일일 카운터·당일 거래 종목은 저장된 날짜가 오늘일 때만 복원한다.
    """
    if not os.path.exists(path):
        return False, set(), {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa: BLE001
        logging.error(f"❌ [리스크 상태] 읽기 실패({path}): {e}")
        return False, set(), {}

    now_epoch = time.time() if now_epoch is None else now_epoch
    guard_data = data.get("guard") or {}
    same_day = data.get("day") == day
    guard.load_dict(guard_data, include_daily=same_day, now_epoch=now_epoch)
    if not same_day:
        return False, set(), {}
    traded = set(data.get("traded_today") or [])
    unknown = dict(data.get("unknown_orders") or {})
    return True, traded, unknown


class Heartbeat:
    """메인 루프의 생존 신호. 메모리 값과 파일(mtime)을 함께 갱신한다."""

    def __init__(self, path: Optional[str] = None, file_interval: float = 30.0):
        self.path = path if path is not None else os.getenv('BOT_HEARTBEAT_FILE', 'logs/bot_heartbeat')
        self.file_interval = file_interval
        self.last_beat = time.time()
        self._last_file_write = 0.0

    def beat(self) -> None:
        now = time.time()
        self.last_beat = now
        if self.path and now - self._last_file_write >= self.file_interval:
            try:
                directory = os.path.dirname(self.path)
                if directory:
                    os.makedirs(directory, exist_ok=True)
                with open(self.path, "w", encoding="utf-8") as f:
                    f.write(str(int(now)))
                self._last_file_write = now
            except Exception as e:  # noqa: BLE001
                logging.warning(f"⚠️ [heartbeat] 파일 기록 실패: {e}")


class Watchdog:
    """마지막 heartbeat가 timeout초를 넘기면 on_stall을 호출한다(기본: 프로세스 종료)."""

    def __init__(self, heartbeat: Heartbeat, timeout: Optional[float] = None,
                 check_interval: float = 30.0,
                 on_stall: Optional[Callable[[float], None]] = None):
        self.heartbeat = heartbeat
        self.timeout = float(timeout if timeout is not None
                             else os.getenv('BOT_WATCHDOG_TIMEOUT', '600'))
        self.check_interval = check_interval
        self.on_stall = on_stall or self._exit_process
        self._thread = None
        self._stop = threading.Event()

    @staticmethod
    def _exit_process(stalled_for: float) -> None:
        logging.critical(
            f"🛑 [watchdog] 메인 루프가 {stalled_for:.0f}초 동안 멈춰 프로세스를 종료합니다. "
            f"(Docker restart 정책으로 재시작되며 리스크 상태는 파일에서 복원됩니다)")
        logging.shutdown()
        os._exit(1)

    def check_once(self, now: Optional[float] = None) -> bool:
        """멈춤이면 on_stall을 호출하고 True를 반환한다."""
        now = time.time() if now is None else now
        stalled_for = now - self.heartbeat.last_beat
        if self.timeout > 0 and stalled_for > self.timeout:
            self.on_stall(stalled_for)
            return True
        return False

    def _run(self) -> None:
        while not self._stop.wait(self.check_interval):
            if self.check_once():
                return

    def start(self) -> None:
        if self.timeout <= 0 or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="bot-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
