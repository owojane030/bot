"""點餐機器人資料模型定義。"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal


class SessionStatus(str, Enum):
    """群組點餐狀態。"""

    OPEN = "open"
    CLOSED = "closed"


class CommandType(str, Enum):
    """支援的訊息指令類型。"""

    ADD_ITEMS = "add_items"
    CANCEL_ITEM = "cancel_item"
    MIXED_ACTIONS = "mixed_actions"
    TERMINATE = "terminate"
    RESET = "reset"
    RESET_AND_APPLY_PENDING = "reset_and_apply_pending"
    RESUME = "resume"
    HELP = "help"
    IGNORE = "ignore"


class OrderActionType(str, Enum):
    """多行訊息中的單筆異動動作類型。"""

    ADD = "add"
    CANCEL = "cancel"


@dataclass(frozen=True)
class OrderAction:
    """單行點餐或取消動作。"""

    action: OrderActionType
    item: str
    quantity: int = 1


@dataclass(frozen=True)
class ParsedItem:
    """解析後的單筆點餐或取消項目。"""

    item: str
    quantity: int = 1


@dataclass(frozen=True)
class ParsedCommand:
    """訊息解析結果。"""

    command_type: CommandType
    items: list[ParsedItem] = field(default_factory=list)
    actions: list[OrderAction] = field(default_factory=list)
    error_message: str | None = None


@dataclass
class OrderRecord:
    """儲存在儲存層的點餐紀錄。"""

    session_id: str
    user_id: str
    user_name: str
    item: str
    quantity: int
    updated_at: str


@dataclass
class PendingEntry:
    """已終止狀態下暫存的待補登點餐。"""

    user_id: str
    user_name: str
    items: list[ParsedItem]


@dataclass
class SessionState:
    """群組/聊天室的點餐狀態與暫存資料。"""

    session_id: str
    status: SessionStatus = SessionStatus.OPEN
    pending_entries: list[PendingEntry] = field(default_factory=list)
    updated_at: str = ""


@dataclass(frozen=True)
class QuickReplyOption:
    """LINE 快速回覆按鈕選項。"""

    label: str
    text: str


@dataclass(frozen=True)
class BotReply:
    """機器人要回覆給 LINE 群組的訊息內容。"""

    text: str
    quick_replies: list[QuickReplyOption] = field(default_factory=list)


SourceType = Literal["group", "room", "user"]
