"""FastAPI Webhook 端點整合測試。"""

import asyncio
import base64
import hashlib
import hmac
import json

import httpx

from app.config import Settings
from app.main import create_app
from app.models import BotReply
from app.repository import InMemoryOrderRepository
from app.service import OrderBotService


class FakeLineClient:
    """記錄回覆內容的假 LINE 客戶端。"""

    def __init__(self) -> None:
        self.replies: list[tuple[str, BotReply]] = []

    def get_display_name(self, source: object, user_id: str) -> str:
        del source
        return {"U1": "小明", "U2": "小華"}.get(user_id, "測試員")

    def reply_message(self, reply_token: str, reply: BotReply) -> None:
        self.replies.append((reply_token, reply))


def _sign_body(secret: str, body: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


async def _run_webhook_flow() -> None:
    secret = "test_channel_secret"
    fake_client = FakeLineClient()
    app = create_app(
        settings=Settings(
            line_channel_secret=secret,
            line_channel_access_token="dummy",
            storage_backend="memory",
        ),
        service=OrderBotService(InMemoryOrderRepository()),
        line_client=fake_client,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        payload = {
            "destination": "Ubot",
            "events": [
                {
                    "type": "message",
                    "replyToken": "rt-1",
                    "source": {"type": "group", "groupId": "G123", "userId": "U1"},
                    "timestamp": 1700000000000,
                    "mode": "active",
                    "webhookEventId": "01FZ74A0TDDPYRVKNK77XKC3ZR",
                    "deliveryContext": {"isRedelivery": False},
                    "message": {
                        "type": "text",
                        "id": "m1",
                        "quoteToken": "q1",
                        "text": "*雞腿飯",
                    },
                },
                {
                    "type": "message",
                    "replyToken": "rt-2",
                    "source": {"type": "group", "groupId": "G123", "userId": "U2"},
                    "timestamp": 1700000001000,
                    "mode": "active",
                    "webhookEventId": "01FZ74A0TDDPYRVKNK77XKC3ZS",
                    "deliveryContext": {"isRedelivery": False},
                    "message": {
                        "type": "text",
                        "id": "m2",
                        "quoteToken": "q2",
                        "text": "-----",
                    },
                },
            ],
        }
        body = json.dumps(payload)

        # 錯誤簽章應回傳 400
        bad_resp = await client.post(
            "/callback", content=body, headers={"X-Line-Signature": "invalid"}
        )
        assert bad_resp.status_code == 400

        # 正確簽章應成功處理並回覆兩則訊息
        sig = _sign_body(secret, body)
        ok_resp = await client.post(
            "/callback", content=body, headers={"X-Line-Signature": sig}
        )
        assert ok_resp.status_code == 200
        assert len(fake_client.replies) == 2
        assert "1. 雞腿飯 x1（小明）" in fake_client.replies[0][1].text
        assert "最終統計" in fake_client.replies[1][1].text


def test_health_and_webhook_flow() -> None:
    asyncio.run(_run_webhook_flow())
