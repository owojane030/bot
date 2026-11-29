"""LINE 訊息指令與點餐內容解析器。"""

import re

from app.models import (
    CommandType,
    OrderAction,
    OrderActionType,
    ParsedCommand,
    ParsedItem,
)

_TERMINATE_RE = re.compile(r"^\s*-{5,}\s*$")
_RESET_RE = re.compile(r"^\*\s*(?:重製|重置)\s*$")
_RESET_APPLY_RE = re.compile(r"^\*\s*重製並計入\s*$")
_RESUME_RE = re.compile(r"^\*\s*(?:接續|繼續)\s*$")
_HELP_RE = re.compile(r"^\*\s*(?:說明|指令|help)\s*$", re.IGNORECASE)
_CANCEL_RE = re.compile(r"^\*\s*取消(?:\s+(.*)|(.*))?$")
_QTY_SUFFIX_RE = re.compile(r"^(.*?)\s*[xX×*]\s*(\d+)\s*$")

MAX_ITEM_QUANTITY = 999

_STANDALONE_CONTROL_PATTERNS = (
    _RESET_APPLY_RE,
    _RESET_RE,
    _RESUME_RE,
    _HELP_RE,
)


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


def _parse_cancel_line(line: str) -> tuple[OrderAction | None, str | None]:
    """解析單行 *取消 指令（有無空白皆可）。"""
    cancel_match = _CANCEL_RE.match(line)
    if not cancel_match:
        return None, None

    raw_target = (cancel_match.group(1) or cancel_match.group(2) or "").strip()
    if not raw_target:
        return None, "請輸入要取消的品項，例如：*取消 雞腿飯"

    parsed_item, err = _parse_item_and_quantity(raw_target)
    if err:
        return None, err
    if parsed_item is None:
        return None, "請輸入要取消的品項，例如：*取消 雞腿飯"

    return (
        OrderAction(
            action=OrderActionType.CANCEL,
            item=parsed_item.item,
            quantity=parsed_item.quantity,
        ),
        None,
    )


def parse_message(text: str) -> ParsedCommand:
    """解析使用者傳送的純文字訊息為對應指令。"""
    if not text:
        return ParsedCommand(command_type=CommandType.IGNORE)

    stripped = text.strip()
    if not stripped:
        return ParsedCommand(command_type=CommandType.IGNORE)

    # 終止與控制指令必須單獨成則傳送才生效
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

    # 多行訊息僅開放 *點餐 與 *取消 混用
    actions: list[OrderAction] = []
    for line in stripped.splitlines():
        line_stripped = line.strip()
        if not line_stripped.startswith("*"):
            continue

        if any(pattern.match(line_stripped) for pattern in _STANDALONE_CONTROL_PATTERNS):
            return ParsedCommand(
                command_type=CommandType.ADD_ITEMS,
                error_message="「*重製」、「*接續」與「*說明」等控制指令請單獨一則訊息傳送，勿與點餐混寫。",
            )

        cancel_action, cancel_err = _parse_cancel_line(line_stripped)
        if cancel_err:
            return ParsedCommand(
                command_type=CommandType.CANCEL_ITEM,
                error_message=cancel_err,
            )
        if cancel_action is not None:
            actions.append(cancel_action)
            continue

        content = line_stripped[1:].strip()
        if not content:
            continue
        parsed_item, err = _parse_item_and_quantity(content)
        if err:
            return ParsedCommand(command_type=CommandType.ADD_ITEMS, error_message=err)
        if parsed_item is not None:
            actions.append(
                OrderAction(
                    action=OrderActionType.ADD,
                    item=parsed_item.item,
                    quantity=parsed_item.quantity,
                )
            )

    if not actions:
        return ParsedCommand(command_type=CommandType.IGNORE)

    action_types = {a.action for a in actions}
    items = [ParsedItem(item=a.item, quantity=a.quantity) for a in actions]

    if action_types == {OrderActionType.ADD}:
        return ParsedCommand(
            command_type=CommandType.ADD_ITEMS,
            items=items,
            actions=actions,
        )

    if action_types == {OrderActionType.CANCEL}:
        return ParsedCommand(
            command_type=CommandType.CANCEL_ITEM,
            items=items,
            actions=actions,
        )

    return ParsedCommand(
        command_type=CommandType.MIXED_ACTIONS,
        actions=actions,
    )
