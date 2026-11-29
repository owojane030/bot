"""FastAPI 應用程式與 LINE Webhook 入口。"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Header, HTTPException, Request
from linebot.v3 import WebhookParser
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.webhooks import (
    GroupSource,
    JoinEvent,
    MessageEvent,
    RoomSource,
    Source,
    TextMessageContent,
    UserSource,
)

from app.config import Settings, get_settings
from app.formatter import format_help_reply
from app.line_client import LineBotClient, LineClientProtocol
from app.repository import (
    GoogleSheetsOrderRepository,
    InMemoryOrderRepository,
    OrderRepository,
)
from app.service import OrderBotService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def extract_session_id(source: Source) -> str:
    """依據群組 / 多人聊天室 / 個人視窗取得獨立的 session_id。"""
    if isinstance(source, GroupSource) and source.group_id:
        return f"group:{source.group_id}"
    if isinstance(source, RoomSource) and source.room_id:
        return f"room:{source.room_id}"
    if isinstance(source, UserSource) and source.user_id:
        return f"user:{source.user_id}"
    return "unknown"


def _build_repository(settings: Settings) -> OrderRepository:
    if settings.storage_backend == "memory":
        logger.warning("目前使用記憶體模式（memory），重啟後資料將會清空。")
        return InMemoryOrderRepository()
    if not settings.google_sheet_id.strip():
        raise ValueError("使用 Google Sheets 模式時，請先設定 GOOGLE_SHEET_ID。")
    return GoogleSheetsOrderRepository(
        sheet_id=settings.google_sheet_id,
        credentials_file=settings.google_credentials_file,
        credentials_json=settings.google_credentials_json,
    )


def create_app(
    settings: Settings | None = None,
    service: OrderBotService | None = None,
    webhook_parser: WebhookParser | None = None,
    line_client: LineClientProtocol | None = None,
) -> FastAPI:
    """建立並設定 FastAPI 應用。"""
    resolved_settings = settings or get_settings()
    app = FastAPI(title="LINE 群組點餐機器人", version="1.0.0")

    state: dict[str, object] = {
        "service": service,
        "parser": webhook_parser,
        "client": line_client,
    }

    def _get_service() -> OrderBotService:
        if state["service"] is None:
            repo = _build_repository(resolved_settings)
            state["service"] = OrderBotService(repo)
        return state["service"]  # type: ignore[return-value]

    def _get_parser() -> WebhookParser:
        if state["parser"] is None:
            if not resolved_settings.line_channel_secret:
                raise ValueError("尚未設定 LINE_CHANNEL_SECRET。")
            state["parser"] = WebhookParser(resolved_settings.line_channel_secret)
        return state["parser"]  # type: ignore[return-value]

    def _get_client() -> LineClientProtocol:
        if state["client"] is None:
            if not resolved_settings.line_channel_access_token:
                raise ValueError("尚未設定 LINE_CHANNEL_ACCESS_TOKEN。")
            state["client"] = LineBotClient(resolved_settings.line_channel_access_token)
        return state["client"]  # type: ignore[return-value]

    @app.get("/")
    @app.get("/health")
    def health_check() -> dict[str, str]:
        return {"status": "ok", "storage_backend": resolved_settings.storage_backend}

    @app.post("/callback")
    async def callback(
        request: Request,
        x_line_signature: str | None = Header(default=None, alias="X-Line-Signature"),
    ) -> dict[str, str]:
        if not x_line_signature:
            raise HTTPException(status_code=400, detail="Missing X-Line-Signature header")

        body_bytes = await request.body()
        body = body_bytes.decode("utf-8")

        try:
            events = _get_parser().parse(body, x_line_signature)
        except InvalidSignatureError as exc:
            raise HTTPException(status_code=400, detail="Invalid signature") from exc

        bot_service = _get_service()
        client = _get_client()

        for event in events:
            if isinstance(event, JoinEvent) and event.reply_token:
                client.reply_message(event.reply_token, format_help_reply())
                continue

            if not isinstance(event, MessageEvent):
                continue
            if not isinstance(event.message, TextMessageContent):
                continue
            if not event.source or not event.reply_token:
                continue

            session_id = extract_session_id(event.source)
            user_id = getattr(event.source, "user_id", "") or "unknown"
            user_name = client.get_display_name(event.source, user_id)

            reply = bot_service.handle_message(
                session_id=session_id,
                user_id=user_id,
                user_name=user_name,
                text=event.message.text,
            )
            if reply is not None:
                client.reply_message(event.reply_token, reply)

        return {"status": "ok"}

    return app


app = create_app()
