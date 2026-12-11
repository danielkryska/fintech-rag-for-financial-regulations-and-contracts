from __future__ import annotations

from dataclasses import dataclass


@dataclass
class StreamSession:
    msg_id: str
    tenant: str
    user_id: str
    last_id: str
    budget_notice: bool
    last_seq: int = 0
