"""LINE 訊息指令與點餐內容解析器。"""

import re

from app.models import CommandType, ParsedCommand, ParsedItem

_TERMINATE_RE = re.compile(r"^\s*-{5,}\s*$")
_RESET_RE = re.compile(r"^\*\s*(?:重製|重置)\s*$")
_RESET_APPLY_RE = re.compile(r"^\*\s*重製並計入\s*$")
_RESUME_RE = re.compile(r"^\*\s*(?:接續|繼續)\s*$")
_HELP_RE = re.compile(r"^\*\s*(?:說明|指令|help)\s*$", re.IGNORECASE)
_CANCEL_RE = re.compile(r"^\*\s*取消(?:\s+(.*)|(.*))?$")
_QTY_SUFFIX_RE = re.compile(r"^(.*?)\s*[xX×*]\s*(\d+)\s*$")

MAX_ITEM_QUANTITY = 999


def _normalize_spaces(text: str) -> str:
    return " ".join(text.split())


def _parse_item_and_quantity(raw_content: str) -> tuple[ParsedItem | None, str | None]:
    """從單行文字解析品項名稱與數量。"""
    cleaned = _normalize_spaces(raw_content)
    if not cleaned:
        return None, None

    match = _QTY_SUFFIX_RE.match(cleaned)
    if match:
        item_name = _normalize_spaces(match.group(1))
        quantity = int(match.group(2))
        if not item_name:
            return None, "請在數量前輸入品項名稱，例如：*紅茶 x2"
        if quantity < 1 or quantity > MAX_ITEM_QUANTITY:
            return None, f"「{item_name}」的數量需介於 1 到 {MAX_ITEM_QUANTITY} 之間。"
        return ParsedItem(item=item_name, quantity=quantity), None

    return ParsedItem(item=cleaned, quantity=1), None


def parse_message(text: str) -> ParsedCommand:
    """解析使用者傳送的純文字訊息為對應指令。"""
    if not text:
        return ParsedCommand(command_type=CommandType.IGNORE)

    stripped = text.strip()
    if not stripped:
        return ParsedCommand(command_type=CommandType.IGNORE)

    if _TERMINATE_RE.match(stripped):
        return ParsedCommand(command_type=CommandType.TERMINATE)

    if _RESET_APPLY_RE.match(stripped):
        return ParsedCommand(command_type=CommandType.RESET_AND_APPLY_PENDING)

    if _RESET_RE.match(stripped):
        return ParsedCommand(command_type=CommandType.RESET)

    if _RESUME_RE.match(stripped):
        return ParsedCommand(command_type=CommandType.RESUME)

    if _HELP_RE.match(stripped):
        return ParsedCommand(command_type=CommandType.HELP)

    cancel_match = _CANCEL_RE.match(stripped)
    if cancel_match:
        raw_target = (cancel_match.group(1) or cancel_match.group(2) or "").strip()
        if not raw_target:
            return ParsedCommand(
                command_type=CommandType.CANCEL_ITEM,
                error_message="請輸入要取消的品項，例如：*取消 雞腿飯",
            )
        parsed_item, err = _parse_item_and_quantity(raw_target)
        if err:
            return ParsedCommand(command_type=CommandType.CANCEL_ITEM, error_message=err)
        if parsed_item is None:
            return ParsedCommand(
                command_type=CommandType.CANCEL_ITEM,
                error_message="請輸入要取消的品項，例如：*取消 雞腿飯",
            )
        return ParsedCommand(command_type=CommandType.CANCEL_ITEM, items=[parsed_item])

    # 支援單則訊息多行點餐，擷取所有以 * 開頭的行
    parsed_items: list[ParsedItem] = []
    for line in stripped.splitlines():
        line_stripped = line.strip()
        if not line_stripped.startswith("*"):
            continue
        content = line_stripped[1:].strip()
        if not content:
            continue
        parsed_item, err = _parse_item_and_quantity(content)
        if err:
            return ParsedCommand(command_type=CommandType.ADD_ITEMS, error_message=err)
        if parsed_item is not None:
            parsed_items.append(parsed_item)

    if parsed_items:
        return ParsedCommand(command_type=CommandType.ADD_ITEMS, items=parsed_items)

    return ParsedCommand(command_type=CommandType.IGNORE)
