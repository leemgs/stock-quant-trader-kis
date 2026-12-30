"""느린 외부 조회를 화면 렌더링과 분리하는 백그라운드 캐시.

대시보드는 페이지를 열 때마다(자동 새로고침 포함) 스크립트를 처음부터 다시
실행한다. KIS 잔고 조회·GitHub 커밋 비교·야후 지수 조회처럼 수 초씩 걸리는
네트워크 호출을 화면을 그리는 도중에 기다리면, 그동안 화면이 비어 있게 된다.

BackgroundCache는 값이 오래되면 별도 스레드에서 새로 가져오고, 화면에는
가지고 있는 값을 바로 돌려준다. 값이 아직 한 번도 없으면 wait초까지만 기다린다.
같은 키의 조회는 동시에 하나만 돈다. 모듈 전역 객체라 프로세스 수명 동안 유지된다.
"""

import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple


class BackgroundCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._values: Dict[str, Tuple[float, Any]] = {}      # key -> (fetched_at, value)
        self._running: Dict[str, threading.Thread] = {}
        self._errors: Dict[str, Tuple[float, str]] = {}

    def _run(self, key: str, fn: Callable[[], Any]) -> None:
        try:
            value = fn()
            with self._lock:
                self._values[key] = (time.time(), value)
                self._errors.pop(key, None)
        except Exception as e:  # noqa: BLE001
            with self._lock:
                self._errors[key] = (time.time(), f"{type(e).__name__}: {e}"[:200])
        finally:
            with self._lock:
                self._running.pop(key, None)

    def _start(self, key: str, fn: Callable[[], Any]) -> threading.Thread:
        with self._lock:
            t = self._running.get(key)
            if t is not None and t.is_alive():
                return t
            t = threading.Thread(target=self._run, args=(key, fn), name=f"bg-{key}", daemon=True)
            self._running[key] = t
        t.start()
        return t

    def get(self, key: str, fn: Callable[[], Any], ttl: float, wait: float = 0.0,
            retry_after: float = 60.0) -> Tuple[Optional[Any], Optional[float]]:
        """(값, 가져온 시각)을 반환한다. 값이 없으면 (None, None).

        - 값이 ttl보다 오래됐으면 백그라운드 갱신을 시작하고 기존 값을 바로 돌려준다.
        - 값이 아예 없으면 갱신을 시작하고 최대 wait초 기다린다.
        - 직전 갱신이 실패했으면 retry_after초 동안은 다시 시도하지 않는다.
        """
        now = time.time()
        with self._lock:
            entry = self._values.get(key)
            err = self._errors.get(key)
        stale = entry is None or now - entry[0] >= ttl
        recently_failed = err is not None and now - err[0] < retry_after
        if stale and not recently_failed:
            t = self._start(key, fn)
            if entry is None and wait > 0:
                t.join(wait)
                with self._lock:
                    entry = self._values.get(key)
        if entry is None:
            return None, None
        return entry[1], entry[0]

    def peek(self, key: str) -> Optional[Any]:
        """갱신을 시작하지 않고 현재 보관값만 본다."""
        with self._lock:
            entry = self._values.get(key)
        return entry[1] if entry else None

    def last_error(self, key: str) -> Optional[str]:
        with self._lock:
            err = self._errors.get(key)
        return err[1] if err else None

    def is_running(self, key: str) -> bool:
        with self._lock:
            t = self._running.get(key)
        return bool(t and t.is_alive())

    def clear(self, key: Optional[str] = None) -> None:
        with self._lock:
            if key is None:
                self._values.clear()
                self._errors.clear()
            else:
                self._values.pop(key, None)
                self._errors.pop(key, None)


# 프로세스 전역 인스턴스 (Streamlit 재실행 사이에도 유지)
BG = BackgroundCache()


_SINGLETON_LOCK = threading.Lock()
_SINGLETONS: Dict[Any, Any] = {}


def singleton(key: Any, factory: Callable[[], Any]) -> Any:
    """프로세스 수명 동안 key별로 한 번만 만든다(None 결과는 캐시하지 않음).

    Streamlit은 대시보드 스크립트를 매 실행마다 새로 돌리므로 스크립트 안의 전역
    변수는 유지되지 않는다. 이 모듈은 한 번만 import되므로 여기에 보관한다.
    """
    with _SINGLETON_LOCK:
        if key in _SINGLETONS:
            return _SINGLETONS[key]
        value = factory()
        if value is not None:
            _SINGLETONS[key] = value
        return value
