"""대시보드 접속 코드 검증.

대시보드는 집 서버에서 외부 인터넷으로 열어 두고 쓰므로, 계좌 잔고·거래 기록이
접속 코드 없이 보이지 않도록 Streamlit 앱 안에서 접속 코드를 확인한다.

접속 코드는 레포에 넣지 않고 .env 로만 받는다.
  - DASHBOARD_ACCESS_CODE_SHA256 : 접속 코드의 SHA-256 해시(16진수). 권장.
  - DASHBOARD_ACCESS_CODE        : 접속 코드 평문. 해시가 없을 때만 사용.
둘 다 비어 있으면 게이트가 꺼진다(기존 동작과 같음).
"""

import hashlib
import hmac
from typing import Optional


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def expected_digest(code_plain: Optional[str], code_sha256: Optional[str]) -> Optional[str]:
    """설정값에서 비교 기준 해시를 구한다. 설정이 없으면 None(게이트 꺼짐)."""
    digest = (code_sha256 or "").strip().lower()
    if digest:
        return digest
    plain = (code_plain or "").strip()
    if plain:
        return _sha256_hex(plain)
    return None


def check_access_code(entered: Optional[str], code_plain: Optional[str],
                      code_sha256: Optional[str]) -> bool:
    """입력한 코드가 설정된 접속 코드와 같은지 상수 시간 비교로 확인한다."""
    expected = expected_digest(code_plain, code_sha256)
    if expected is None:
        return True
    if not entered:
        return False
    return hmac.compare_digest(_sha256_hex(entered.strip()), expected)


def session_token(code_plain: Optional[str], code_sha256: Optional[str]) -> Optional[str]:
    """자동 새로고침(페이지 전체 리로드) 뒤에도 접속 코드를 다시 묻지 않도록
    URL에 남기는 토큰. 접속 코드 해시에서 한 번 더 파생한 값이라 코드 자체는
    드러나지 않고, 접속 코드를 바꾸면 기존 토큰은 무효가 된다."""
    expected = expected_digest(code_plain, code_sha256)
    if expected is None:
        return None
    return hashlib.sha256(f"quantflow-dashboard:{expected}".encode("utf-8")).hexdigest()[:32]


def check_session_token(token: Optional[str], code_plain: Optional[str],
                        code_sha256: Optional[str]) -> bool:
    expected = session_token(code_plain, code_sha256)
    if expected is None:
        return True
    if not token:
        return False
    return hmac.compare_digest(str(token), expected)
