"""點餐紀錄與群組狀態儲存層（支援 Google Sheets 與記憶體測試模式）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import OrderedDict
from datetime import datetime, timezone, timedelta
import json
import threading
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from app.formatter import aggregate_orders
from app.models import (
    OrderRecord,
    ParsedItem,
    PendingEntry,
    SessionState,
    SessionStatus,
)

TAIPEI_TZ = timezone(timedelta(hours=8))

ORDERS_HEADERS = ["session_id", "user_id", "user_name", "item", "quantity", "updated_at"]
SESSIONS_HEADERS = ["session_id", "status", "pending_json", "updated_at"]
ORDERED_USERS_HEADERS = [
    "session_id",
    "user_id",
    "user_name",
    "total_quantity",
    "items_summary",
    "updated_at",
]
SUMMARY_HEADERS = ["session_id", "item", "total_quantity", "buyers", "updated_at"]

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _now_iso() -> str:
    return datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _serialize_pending(entries: list[PendingEntry]) -> str:
    payload = [
        {
            "user_id": e.user_id,
            "user_name": e.user_name,
            "items": [{"item": i.item, "quantity": i.quantity} for i in e.items],
        }
        for e in entries
    ]
    return json.dumps(payload, ensure_ascii=False)


def _deserialize_pending(raw: str) -> list[PendingEntry]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []

    entries: list[PendingEntry] = []
    for entry in data:
        items = [
            ParsedItem(item=str(i["item"]), quantity=int(i["quantity"]))
            for i in entry.get("items", [])
        ]
        if items:
            entries.append(
                PendingEntry(
                    user_id=str(entry["user_id"]),
                    user_name=str(entry["user_name"]),
                    items=items,
                )
            )
    return entries


def _apply_added_items(
    records: list[OrderRecord],
    session_id: str,
    entries: list[tuple[str, str, list[ParsedItem]]],
    timestamp: str,
) -> list[OrderRecord]:
    """將新點餐項目合併至現有紀錄中，維持原有品項順序。"""
    updated = list(records)
    index_by_key: dict[tuple[str, str], int] = {
        (r.user_id, r.item): idx for idx, r in enumerate(updated)
    }

    for user_id, user_name, items in entries:
        for parsed in items:
            key = (user_id, parsed.item)
            if key in index_by_key:
                existing = updated[index_by_key[key]]
                existing.quantity += parsed.quantity
                existing.user_name = user_name
                existing.updated_at = timestamp
            else:
                index_by_key[key] = len(updated)
                updated.append(
                    OrderRecord(
                        session_id=session_id,
                        user_id=user_id,
                        user_name=user_name,
                        item=parsed.item,
                        quantity=parsed.quantity,
                        updated_at=timestamp,
                    )
                )
    return updated


def _apply_cancel_item(
    records: list[OrderRecord],
    user_id: str,
    item_name: str,
    quantity: int,
    timestamp: str,
) -> tuple[int, list[OrderRecord]]:
    """取消指定使用者的單一品項數量，回傳實際取消數量與更新後紀錄。"""
    removed = 0
    new_records: list[OrderRecord] = []
    for record in records:
        if record.user_id == user_id and record.item == item_name and removed == 0:
            removed = min(record.quantity, quantity)
            remaining = record.quantity - removed
            if remaining > 0:
                new_records.append(
                    OrderRecord(
                        session_id=record.session_id,
                        user_id=record.user_id,
                        user_name=record.user_name,
                        item=record.item,
                        quantity=remaining,
                        updated_at=timestamp,
                    )
                )
        else:
            new_records.append(record)
    return removed, new_records


def _build_ordered_user_rows(
    session_id: str, records: list[OrderRecord], timestamp: str
) -> list[list[Any]]:
    """建立「已點餐人員」獨立分頁的資料列。"""
    per_user: OrderedDict[str, tuple[str, list[tuple[str, int]]]] = OrderedDict()
    for record in records:
        if record.quantity <= 0:
            continue
        if record.user_id not in per_user:
            per_user[record.user_id] = (record.user_name, [])
        _, user_items = per_user[record.user_id]
        per_user[record.user_id] = (record.user_name, user_items)
        user_items.append((record.item, record.quantity))

    rows: list[list[Any]] = []
    for user_id, (user_name, user_items) in per_user.items():
        total_qty = sum(qty for _, qty in user_items)
        summary_text = "、".join(
            f"{item} x{qty}" if qty > 1 else item for item, qty in user_items
        )
        rows.append([session_id, user_id, user_name, total_qty, summary_text, timestamp])
    return rows


def _build_summary_rows(
    session_id: str, records: list[OrderRecord], timestamp: str
) -> list[list[Any]]:
    """建立「品項統計」分頁的資料列。"""
    item_summaries, _, _ = aggregate_orders(records)
    rows: list[list[Any]] = []
    for item_name, item_total, buyers in item_summaries:
        buyers_text = "、".join(
            f"{name} x{qty}" if qty > 1 else name for name, qty in buyers
        )
        rows.append([session_id, item_name, item_total, buyers_text, timestamp])
    return rows


class OrderRepository(ABC):
    """點餐儲存層抽象介面。"""

    @abstractmethod
    def get_session(self, session_id: str) -> SessionState:
        """取得群組狀態，若不存在則回傳預設開啟狀態。"""

    @abstractmethod
    def save_session(self, state: SessionState) -> None:
        """儲存群組狀態與暫存資料。"""

    @abstractmethod
    def list_orders(self, session_id: str) -> list[OrderRecord]:
        """列出群組目前所有點餐紀錄。"""

    @abstractmethod
    def add_items(
        self,
        session_id: str,
        entries: list[tuple[str, str, list[ParsedItem]]],
    ) -> list[OrderRecord]:
        """新增多筆點餐項目並回傳群組最新紀錄。"""

    @abstractmethod
    def cancel_item(
        self,
        session_id: str,
        user_id: str,
        item_name: str,
        quantity: int,
    ) -> tuple[int, list[OrderRecord]]:
        """取消使用者的特定品項，回傳取消數量與群組最新紀錄。"""

    @abstractmethod
    def clear_orders(self, session_id: str) -> None:
        """清空群組的所有點餐紀錄。"""


class InMemoryOrderRepository(OrderRepository):
    """記憶體儲存實作（供單元測試與本機快速驗證使用）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, SessionState] = {}
        self._orders: dict[str, list[OrderRecord]] = {}

    def get_session(self, session_id: str) -> SessionState:
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return SessionState(session_id=session_id, status=SessionStatus.OPEN)
            return SessionState(
                session_id=state.session_id,
                status=state.status,
                pending_entries=list(state.pending_entries),
                updated_at=state.updated_at,
            )

    def save_session(self, state: SessionState) -> None:
        with self._lock:
            self._sessions[state.session_id] = SessionState(
                session_id=state.session_id,
                status=state.status,
                pending_entries=list(state.pending_entries),
                updated_at=_now_iso(),
            )

    def list_orders(self, session_id: str) -> list[OrderRecord]:
        with self._lock:
            return [
                OrderRecord(
                    session_id=r.session_id,
                    user_id=r.user_id,
                    user_name=r.user_name,
                    item=r.item,
                    quantity=r.quantity,
                    updated_at=r.updated_at,
                )
                for r in self._orders.get(session_id, [])
            ]

    def add_items(
        self,
        session_id: str,
        entries: list[tuple[str, str, list[ParsedItem]]],
    ) -> list[OrderRecord]:
        with self._lock:
            now = _now_iso()
            current = self._orders.get(session_id, [])
            updated = _apply_added_items(current, session_id, entries, now)
            self._orders[session_id] = updated
            return self.list_orders(session_id)

    def cancel_item(
        self,
        session_id: str,
        user_id: str,
        item_name: str,
        quantity: int,
    ) -> tuple[int, list[OrderRecord]]:
        with self._lock:
            now = _now_iso()
            current = self._orders.get(session_id, [])
            removed, updated = _apply_cancel_item(current, user_id, item_name, quantity, now)
            self._orders[session_id] = updated
            return removed, self.list_orders(session_id)

    def clear_orders(self, session_id: str) -> None:
        with self._lock:
            self._orders[session_id] = []


class GoogleSheetsOrderRepository(OrderRepository):
    """Google Sheets 儲存實作，自動維護 orders、sessions、ordered_users 與 summary 四個分頁。"""

    def __init__(
        self,
        sheet_id: str,
        credentials_file: str = "",
        credentials_json: str = "",
        client: gspread.Client | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._sheet_id = sheet_id
        self._client = client or self._create_client(credentials_file, credentials_json)
        self._spreadsheet = self._client.open_by_key(sheet_id)
        self._worksheets: dict[str, gspread.Worksheet] = {}
        self._ensure_worksheets()

    @staticmethod
    def _create_client(credentials_file: str, credentials_json: str) -> gspread.Client:
        if credentials_json.strip():
            info = json.loads(credentials_json)
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)
            return gspread.authorize(creds)
        if credentials_file.strip():
            creds = Credentials.from_service_account_file(credentials_file, scopes=SCOPES)
            return gspread.authorize(creds)
        raise ValueError(
            "使用 Google Sheets 儲存時，必須設定 GOOGLE_CREDENTIALS_FILE 或 GOOGLE_CREDENTIALS_JSON。"
        )

    def _ensure_worksheets(self) -> None:
        specs = {
            "orders": ORDERS_HEADERS,
            "sessions": SESSIONS_HEADERS,
            "ordered_users": ORDERED_USERS_HEADERS,
            "summary": SUMMARY_HEADERS,
        }
        existing = {ws.title: ws for ws in self._spreadsheet.worksheets()}
        for title, headers in specs.items():
            ws = existing.get(title)
            if ws is None:
                ws = self._spreadsheet.add_worksheet(title=title, rows=200, cols=len(headers))
                ws.update(values=[headers], range_name="A1", value_input_option="RAW")
            else:
                first_row = ws.row_values(1)
                if first_row != headers:
                    ws.update(values=[headers], range_name="A1", value_input_option="RAW")
            self._worksheets[title] = ws

    def _read_all_data_rows(self, title: str) -> list[list[str]]:
        all_rows = self._worksheets[title].get_all_values()
        if len(all_rows) <= 1:
            return []
        return all_rows[1:]

    def _replace_session_rows(
        self,
        title: str,
        headers: list[str],
        session_id: str,
        new_session_rows: list[list[Any]],
    ) -> None:
        ws = self._worksheets[title]
        existing_rows = self._read_all_data_rows(title)
        kept_rows = [row for row in existing_rows if row and row[0] != session_id]
        all_rows = [headers, *kept_rows, *new_session_rows]
        ws.clear()
        ws.update(values=all_rows, range_name="A1", value_input_option="RAW")

    def _sync_derived_sheets(
        self, session_id: str, session_records: list[OrderRecord], timestamp: str
    ) -> None:
        ordered_user_rows = _build_ordered_user_rows(session_id, session_records, timestamp)
        summary_rows = _build_summary_rows(session_id, session_records, timestamp)
        self._replace_session_rows(
            "ordered_users", ORDERED_USERS_HEADERS, session_id, ordered_user_rows
        )
        self._replace_session_rows("summary", SUMMARY_HEADERS, session_id, summary_rows)

    def _parse_order_rows(self, rows: list[list[str]], session_id: str) -> list[OrderRecord]:
        records: list[OrderRecord] = []
        for row in rows:
            if len(row) < 5 or row[0] != session_id:
                continue
            try:
                qty = int(row[4])
            except ValueError:
                continue
            if qty <= 0:
                continue
            records.append(
                OrderRecord(
                    session_id=row[0],
                    user_id=row[1],
                    user_name=row[2],
                    item=row[3],
                    quantity=qty,
                    updated_at=row[5] if len(row) > 5 else "",
                )
            )
        return records

    def get_session(self, session_id: str) -> SessionState:
        with self._lock:
            for row in self._read_all_data_rows("sessions"):
                if row and row[0] == session_id:
                    status_val = row[1] if len(row) > 1 else SessionStatus.OPEN.value
                    try:
                        status = SessionStatus(status_val)
                    except ValueError:
                        status = SessionStatus.OPEN
                    pending_raw = row[2] if len(row) > 2 else ""
                    updated_at = row[3] if len(row) > 3 else ""
                    return SessionState(
                        session_id=session_id,
                        status=status,
                        pending_entries=_deserialize_pending(pending_raw),
                        updated_at=updated_at,
                    )
            return SessionState(session_id=session_id, status=SessionStatus.OPEN)

    def save_session(self, state: SessionState) -> None:
        with self._lock:
            now = _now_iso()
            new_row = [
                state.session_id,
                state.status.value,
                _serialize_pending(state.pending_entries),
                now,
            ]
            self._replace_session_rows(
                "sessions", SESSIONS_HEADERS, state.session_id, [new_row]
            )

    def list_orders(self, session_id: str) -> list[OrderRecord]:
        with self._lock:
            rows = self._read_all_data_rows("orders")
            return self._parse_order_rows(rows, session_id)

    def add_items(
        self,
        session_id: str,
        entries: list[tuple[str, str, list[ParsedItem]]],
    ) -> list[OrderRecord]:
        with self._lock:
            now = _now_iso()
            all_rows = self._read_all_data_rows("orders")
            current = self._parse_order_rows(all_rows, session_id)
            updated = _apply_added_items(current, session_id, entries, now)
            new_session_rows = [
                [r.session_id, r.user_id, r.user_name, r.item, r.quantity, r.updated_at]
                for r in updated
            ]
            self._replace_session_rows("orders", ORDERS_HEADERS, session_id, new_session_rows)
            self._sync_derived_sheets(session_id, updated, now)
            return updated

    def cancel_item(
        self,
        session_id: str,
        user_id: str,
        item_name: str,
        quantity: int,
    ) -> tuple[int, list[OrderRecord]]:
        with self._lock:
            now = _now_iso()
            all_rows = self._read_all_data_rows("orders")
            current = self._parse_order_rows(all_rows, session_id)
            removed, updated = _apply_cancel_item(current, user_id, item_name, quantity, now)
            if removed > 0:
                new_session_rows = [
                    [r.session_id, r.user_id, r.user_name, r.item, r.quantity, r.updated_at]
                    for r in updated
                ]
                self._replace_session_rows(
                    "orders", ORDERS_HEADERS, session_id, new_session_rows
                )
                self._sync_derived_sheets(session_id, updated, now)
            return removed, updated

    def clear_orders(self, session_id: str) -> None:
        with self._lock:
            now = _now_iso()
            self._replace_session_rows("orders", ORDERS_HEADERS, session_id, [])
            self._sync_derived_sheets(session_id, [], now)
