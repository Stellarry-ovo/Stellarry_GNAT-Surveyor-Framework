from __future__ import annotations

import threading
import time


CONFIRMATION = "我已确认并同意协议"
CONFIRMATION_EN = "I agree to the terms"


class AgreementGate:
    def __init__(self, timeout_seconds: float = 60.0, language: str = "zh-CN") -> None:
        self.confirmation = CONFIRMATION_EN if language == "en" else CONFIRMATION
        self.started = time.monotonic()
        self.deadline = self.started + float(timeout_seconds)
        self.accepted = False
        self._lock = threading.Lock()

    def accept(self, text: str) -> None:
        with self._lock:
            if time.monotonic() > self.deadline:
                raise TimeoutError("协议确认已超时，程序即将关闭")
            if str(text).strip() != self.confirmation:
                raise ValueError("请输入完整确认文本")
            self.accepted = True

    def status(self) -> dict[str, object]:
        remaining = max(0, int(self.deadline - time.monotonic() + 0.999))
        return {"accepted": self.accepted, "remaining_seconds": remaining}

    def require(self) -> None:
        if not self.accepted:
            raise PermissionError("请先确认用户协议")
