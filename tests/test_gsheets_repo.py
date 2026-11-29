"""Google Sheets 儲存層邏輯測試（使用記憶體模擬 Worksheet）。"""

from app.models import ParsedItem, PendingEntry, SessionState, SessionStatus
from app.repository import GoogleSheetsOrderRepository


class FakeWorksheet:
    """模擬 gspread Worksheet 行為。"""

    def __init__(self, title: str) -> None:
        self.title = title
        self._rows: list[list[str]] = []

    def row_values(self, row: int) -> list[str]:
        idx = row - 1
        if 0 <= idx < len(self._rows):
            return list(self._rows[idx])
        return []

    def get_all_values(self) -> list[list[str]]:
        return [list(r) for r in self._rows]

    def clear(self) -> None:
        self._rows = []

    def update(
        self,
        values: list[list[object]],
        range_name: str = "A1",
        value_input_option: str = "RAW",
    ) -> None:
        del range_name, value_input_option
        self._rows = [[str(cell) for cell in row] for row in values]


class FakeSpreadsheet:
    """模擬 gspread Spreadsheet 行為。"""

    def __init__(self) -> None:
        self._sheets: dict[str, FakeWorksheet] = {}

    def worksheets(self) -> list[FakeWorksheet]:
        return list(self._sheets.values())

    def add_worksheet(self, title: str, rows: int, cols: int) -> FakeWorksheet:
        del rows, cols
        ws = FakeWorksheet(title)
        self._sheets[title] = ws
        return ws


class FakeGspreadClient:
    """模擬 gspread Client。"""

    def __init__(self) -> None:
        self.spreadsheet = FakeSpreadsheet()

    def open_by_key(self, key: str) -> FakeSpreadsheet:
        del key
        return self.spreadsheet


def test_gsheets_repo_syncs_all_four_worksheets_and_isolates_sessions() -> None:
    fake_client = FakeGspreadClient()
    repo = GoogleSheetsOrderRepository(sheet_id="dummy", client=fake_client)  # type: ignore[arg-type]

    repo.add_items("group:1", [("u1", "小明", [ParsedItem("雞腿飯", 1), ParsedItem("紅茶", 2)])])
    repo.add_items("group:2", [("u2", "小華", [ParsedItem("牛肉麵", 1)])])

    assert len(repo.list_orders("group:1")) == 2
    assert len(repo.list_orders("group:2")) == 1

    ordered_users_rows = fake_client.spreadsheet._sheets["ordered_users"].get_all_values()
    assert ordered_users_rows[0][0] == "session_id"
    assert len(ordered_users_rows) == 3  # header + u1 + u2
    assert ordered_users_rows[1][2] == "小明"
    assert ordered_users_rows[1][3] == "3"

    summary_rows = fake_client.spreadsheet._sheets["summary"].get_all_values()
    assert len(summary_rows) == 4  # header + 雞腿飯 + 紅茶 + 牛肉麵

    # 測試 session 狀態與暫存序列化
    repo.save_session(
        SessionState(
            session_id="group:1",
            status=SessionStatus.CLOSED,
            pending_entries=[PendingEntry("u3", "小美", [ParsedItem("綠茶", 1)])],
        )
    )
    loaded = repo.get_session("group:1")
    assert loaded.status == SessionStatus.CLOSED
    assert len(loaded.pending_entries) == 1
    assert loaded.pending_entries[0].items[0] == ParsedItem("綠茶", 1)

    # 清除 group:1 不影響 group:2
    repo.clear_orders("group:1")
    assert repo.list_orders("group:1") == []
    assert len(repo.list_orders("group:2")) == 1
