"""點餐機器人核心商業邏輯服務。"""

from app.formatter import (
    format_active_list_reply,
    format_closed_prompt_reply,
    format_help_reply,
    format_terminated_reply,
)
from app.models import (
    BotReply,
    CommandType,
    OrderAction,
    OrderActionType,
    ParsedItem,
    PendingEntry,
    SessionState,
    SessionStatus,
)
from app.parser import parse_message
from app.repository import OrderRepository


class OrderBotService:
    """協調指令解析、狀態轉換、紀錄儲存與訊息回覆。"""

    def __init__(self, repository: OrderRepository) -> None:
        self._repo = repository

    def _apply_pending_entries(
        self, session_id: str, pending_entries: list[PendingEntry]
    ) -> list:
        grouped_entries = [
            (entry.user_id, entry.user_name, entry.items) for entry in pending_entries
        ]
        return self._repo.add_items(session_id, grouped_entries)

    def _execute_actions(
        self,
        session_id: str,
        user_id: str,
        user_name: str,
        actions: list[OrderAction],
    ) -> BotReply:
        """依序執行單行或多行的點餐與取消動作，統一回覆最新統計。"""
        if len(actions) == 1 and actions[0].action == OrderActionType.CANCEL:
            target = actions[0]
            removed_qty, records = self._repo.cancel_item(
                session_id, user_id, target.item, target.quantity
            )
            if removed_qty == 0:
                return BotReply(
                    text=f"ℹ️ {user_name} 目前沒有點「{target.item}」，紀錄未異動。"
                )
            return format_active_list_reply(
                records,
                notice=f"🗑️ 已為 {user_name} 取消「{target.item}」x{removed_qty}",
            )

        notices: list[str] = []
        records: list = []
        for act in actions:
            if act.action == OrderActionType.ADD:
                records = self._repo.add_items(
                    session_id,
                    [(user_id, user_name, [ParsedItem(act.item, act.quantity)])],
                )
                notices.append(f"✅ 已為 {user_name} 新增「{act.item}」x{act.quantity}")
            else:
                removed_qty, records = self._repo.cancel_item(
                    session_id, user_id, act.item, act.quantity
                )
                if removed_qty == 0:
                    notices.append(f"ℹ️ {user_name} 目前沒有點「{act.item}」，無法取消")
                else:
                    notices.append(
                        f"🗑️ 已為 {user_name} 取消「{act.item}」x{removed_qty}"
                    )

        return format_active_list_reply(records, notice="\n".join(notices))

    def handle_message(
        self,
        session_id: str,
        user_id: str,
        user_name: str,
        text: str,
    ) -> BotReply | None:
        """處理單則文字訊息，若無需回覆則回傳 None。"""
        parsed = parse_message(text)
        if parsed.command_type == CommandType.IGNORE:
            return None

        if parsed.command_type == CommandType.HELP:
            return format_help_reply()

        if parsed.error_message:
            return BotReply(text=parsed.error_message)

        session = self._repo.get_session(session_id)

        if parsed.command_type == CommandType.TERMINATE:
            session.status = SessionStatus.CLOSED
            session.pending_entries = []
            self._repo.save_session(session)
            records = self._repo.list_orders(session_id)
            return format_terminated_reply(records)

        if parsed.command_type == CommandType.RESET:
            self._repo.clear_orders(session_id)
            self._repo.save_session(
                SessionState(session_id=session_id, status=SessionStatus.OPEN)
            )
            return BotReply(
                text=(
                    "🔄 已重製清空所有點餐紀錄，可以開始新一輪點餐囉！\n"
                    "輸入「*餐點名稱」即可點餐。"
                )
            )

        if parsed.command_type == CommandType.RESET_AND_APPLY_PENDING:
            pending = list(session.pending_entries)
            self._repo.clear_orders(session_id)
            self._repo.save_session(
                SessionState(session_id=session_id, status=SessionStatus.OPEN)
            )
            if pending:
                records = self._apply_pending_entries(session_id, pending)
                return format_active_list_reply(
                    records, notice="🔄 已重製清空舊紀錄，並自動補登剛剛的點餐！"
                )
            return BotReply(
                text=(
                    "🔄 已重製清空所有點餐紀錄，可以開始新一輪點餐囉！\n"
                    "輸入「*餐點名稱」即可點餐。"
                )
            )

        if parsed.command_type == CommandType.RESUME:
            was_closed = session.status == SessionStatus.CLOSED
            pending = list(session.pending_entries)
            self._repo.save_session(
                SessionState(session_id=session_id, status=SessionStatus.OPEN)
            )
            if pending:
                records = self._apply_pending_entries(session_id, pending)
                return format_active_list_reply(
                    records, notice="▶️ 已接續上次點單，並補登暫存的點餐！"
                )
            records = self._repo.list_orders(session_id)
            if was_closed:
                return format_active_list_reply(
                    records, notice="▶️ 已重新開啟上次點單，可以繼續點餐囉！"
                )
            return format_active_list_reply(records, notice="ℹ️ 目前點單正在進行中：")

        if parsed.command_type == CommandType.ADD_ITEMS:
            if session.status == SessionStatus.CLOSED:
                session.pending_entries.append(
                    PendingEntry(
                        user_id=user_id,
                        user_name=user_name,
                        items=parsed.items,
                    )
                )
                self._repo.save_session(session)
                return format_closed_prompt_reply(session.pending_entries)

            records = self._repo.add_items(
                session_id, [(user_id, user_name, parsed.items)]
            )
            return format_active_list_reply(records)

        if parsed.command_type in (CommandType.CANCEL_ITEM, CommandType.MIXED_ACTIONS):
            if session.status == SessionStatus.CLOSED:
                return format_closed_prompt_reply(
                    session.pending_entries,
                    notice="⚠️ 目前點單已終止收單，無法直接取消或異動品項。",
                )
            actions = parsed.actions or [
                OrderAction(
                    action=OrderActionType.CANCEL,
                    item=item.item,
                    quantity=item.quantity,
                )
                for item in parsed.items
            ]
            return self._execute_actions(session_id, user_id, user_name, actions)

        return None
