from collections import OrderedDict, deque
from dataclasses import dataclass, field
import re
from threading import Lock
from time import monotonic

from app.schemas import AnalysisPlan

SESSION_ID_PATTERN = r"^pbi-chat-[a-f0-9]{32}$"
_MAX_SESSIONS = 64
_MAX_MESSAGES = 40
_MAX_PLANNER_MESSAGES = 6
_IDLE_SECONDS = 3600


@dataclass
class Conversation:
    expires_at: float
    messages: deque[dict[str, str]] = field(default_factory=lambda: deque(maxlen=_MAX_MESSAGES))
    planner_messages: deque[dict[str, str]] = field(default_factory=lambda: deque(maxlen=_MAX_PLANNER_MESSAGES))
    dataset_id: str | None = None
    plan: AnalysisPlan | None = None


_histories: OrderedDict[tuple[str, bytes], Conversation] = OrderedDict()
_lock = Lock()


def is_visual_session(session_id: str) -> bool:
    return re.fullmatch(SESSION_ID_PATTERN, session_id) is not None


def _prune() -> None:
    now = monotonic()
    while _histories and next(iter(_histories.values())).expires_at <= now:
        _histories.popitem(last=False)


def begin_exchange(model_id: str, pairing_id: bytes, dataset_id: str | None) -> tuple[Conversation, dict | None]:
    key = (model_id, pairing_id)
    with _lock:
        _prune()
        entry = _histories.get(key)
        if entry is None or entry.dataset_id != dataset_id:
            entry = Conversation(expires_at=monotonic() + _IDLE_SECONDS, dataset_id=dataset_id)
            _histories[key] = entry
            _histories.move_to_end(key)
        while len(_histories) > _MAX_SESSIONS:
            _histories.popitem(last=False)
        context = None
        if entry.planner_messages:
            context = {
                "recent_messages": list(entry.planner_messages),
                "previous_plan": entry.plan.model_dump(mode="json", exclude_none=True, exclude_defaults=True) if entry.plan else None,
            }
        return entry, context


def append_exchange(
    model_id: str, pairing_id: bytes, entry: Conversation, question: str, answer: str, plan: AnalysisPlan | None,
) -> None:
    key = (model_id, pairing_id)
    user_message = {"role": "user", "content": question}
    outcome = "The query completed." if plan is not None else "No analysis query ran."
    with _lock:
        if _histories.get(key) is not entry:
            return
        entry.messages.extend((user_message, {"role": "assistant", "content": answer[:8000]}))
        entry.planner_messages.extend((user_message, {"role": "assistant", "content": outcome}))
        if plan is not None:
            entry.plan = plan.model_copy(deep=True)
        entry.expires_at = monotonic() + _IDLE_SECONDS
        _histories.move_to_end(key)


def read_history(model_id: str, pairing_id: bytes) -> list[dict[str, str]]:
    with _lock:
        _prune()
        entry = _histories.get((model_id, pairing_id))
        return list(entry.messages) if entry else []


def clear_history(model_id: str, pairing_id: bytes) -> None:
    with _lock:
        _histories.pop((model_id, pairing_id), None)
