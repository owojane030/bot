"""LINE Messaging API v3 客戶端封裝（身分查詢與訊息回覆）。"""

from __future__ import annotations

import logging
from typing import Protocol

from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    MessageAction,
    MessagingApi,
    QuickReply,
    QuickReplyItem,
    ReplyMessageRequest,
    TextMessage,
)
from linebot.v3.webhooks import GroupSource, RoomSource, Source, UserSource

from app.models import BotReply

logger = logging.getLogger(__name__)


class LineClientProtocol(Protocol):
    """LINE 客戶端介面，方便單元測試替換。"""

    def get_display_name(self, source: Source, user_id: str) -> str:
        """查詢發訊者的 LINE 顯示名稱。"""

    def reply_message(self, reply_token: str, reply: BotReply) -> None:
        """回覆文字訊息與可選的快速回覆按鈕。"""


class LineBotClient:
    """使用 line-bot-sdk v3 與 LINE 平台互動。"""

    def __init__(self, channel_access_token: str) -> None:
        self._config = Configuration(access_token=channel_access_token)

    def _build_api(self) -> ApiClient:
        return ApiClient(self._config)

    def get_display_name(self, source: Source, user_id: str) -> str:
        if not user_id:
            return "未知成員"

        try:
            with self._build_api() as api_client:
                api = MessagingApi(api_client)
                if isinstance(source, GroupSource) and source.group_id:
                    profile = api.get_group_member_profile(source.group_id, user_id)
                    return profile.display_name or "群組成員"
                if isinstance(source, RoomSource) and source.room_id:
                    profile = api.get_room_member_profile(source.room_id, user_id)
                    return profile.display_name or "聊天室成員"
                if isinstance(source, UserSource):
                    profile = api.get_profile(user_id)
                    return profile.display_name or "使用者"
        except Exception as exc:  # noqa: BLE001
            logger.warning("取得 LINE 使用者名稱失敗 (user_id=%s): %s", user_id, exc)

        return f"成員({user_id[-4:]})" if len(user_id) >= 4 else "群組成員"

    def reply_message(self, reply_token: str, reply: BotReply) -> None:
        quick_reply = None
        if reply.quick_replies:
            items = [
                QuickReplyItem(
                    action=MessageAction(label=opt.label[:20], text=opt.text)
                )
                for opt in reply.quick_replies
            ]
            quick_reply = QuickReply(items=items)

        message = TextMessage(text=reply.text[:5000], quick_reply=quick_reply)
        with self._build_api() as api_client:
            api = MessagingApi(api_client)
            api.reply_message(
                ReplyMessageRequest(reply_token=reply_token, messages=[message])
            )
