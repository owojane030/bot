"""訊息解析器測試。"""

from app.models import CommandType, OrderAction, OrderActionType, ParsedItem
from app.parser import parse_message


def test_parse_add_single_item_variants() -> None:
    assert parse_message("*雞腿飯").items == [ParsedItem("雞腿飯", 1)]
    assert parse_message("* 雞腿飯").items == [ParsedItem("雞腿飯", 1)]
    assert parse_message("  *   排骨便當  ").items == [ParsedItem("排骨便當", 1)]


def test_parse_add_with_quantity() -> None:
    assert parse_message("*紅茶 x2").items == [ParsedItem("紅茶", 2)]
    assert parse_message("*紅茶*3").items == [ParsedItem("紅茶", 3)]
    assert parse_message("* 珍珠奶茶 × 4").items == [ParsedItem("珍珠奶茶", 4)]
    assert parse_message("*1號餐").items == [ParsedItem("1號餐", 1)]
    assert parse_message("*X戰警套餐").items == [ParsedItem("X戰警套餐", 1)]


def test_parse_multiline_orders() -> None:
    msg = "大家我要點：\n*雞腿飯\n* 紅茶 x2\n\n*滷蛋*3"
    parsed = parse_message(msg)
    assert parsed.command_type == CommandType.ADD_ITEMS
    assert parsed.items == [
        ParsedItem("雞腿飯", 1),
        ParsedItem("紅茶", 2),
        ParsedItem("滷蛋", 3),
    ]


def test_parse_terminate_requires_five_or_more_hyphens() -> None:
    assert parse_message("----").command_type == CommandType.IGNORE
    assert parse_message("-----").command_type == CommandType.TERMINATE
    assert parse_message("  -------  ").command_type == CommandType.TERMINATE
    assert parse_message("---a---").command_type == CommandType.IGNORE


def test_parse_reset_and_resume_commands() -> None:
    assert parse_message("*重製").command_type == CommandType.RESET
    assert parse_message("* 重製").command_type == CommandType.RESET
    assert parse_message("*重置").command_type == CommandType.RESET
    assert parse_message("*重製並計入").command_type == CommandType.RESET_AND_APPLY_PENDING
    assert parse_message("*接續").command_type == CommandType.RESUME
    assert parse_message("* 繼續").command_type == CommandType.RESUME


def test_parse_cancel_command() -> None:
    parsed = parse_message("*取消 雞腿飯")
    assert parsed.command_type == CommandType.CANCEL_ITEM
    assert parsed.items == [ParsedItem("雞腿飯", 1)]

    parsed_no_space = parse_message("*取消紅茶")
    assert parsed_no_space.command_type == CommandType.CANCEL_ITEM
    assert parsed_no_space.items == [ParsedItem("紅茶", 1)]

    parsed_qty = parse_message("* 取消 紅茶 x2")
    assert parsed_qty.command_type == CommandType.CANCEL_ITEM
    assert parsed_qty.items == [ParsedItem("紅茶", 2)]

    missing = parse_message("*取消")
    assert missing.command_type == CommandType.CANCEL_ITEM
    assert missing.error_message is not None


def test_parse_multiline_mixed_add_and_cancel() -> None:
    parsed = parse_message("*綠茶\n*取消 紅茶\n*取消奶茶 x2")
    assert parsed.command_type == CommandType.MIXED_ACTIONS
    assert parsed.actions == [
        OrderAction(OrderActionType.ADD, "綠茶", 1),
        OrderAction(OrderActionType.CANCEL, "紅茶", 1),
        OrderAction(OrderActionType.CANCEL, "奶茶", 2),
    ]


def test_standalone_control_commands_not_triggered_in_multiline() -> None:
    # 多行夾雜 ----- 不應觸發終止
    with_dashes = parse_message("*綠茶\n-----")
    assert with_dashes.command_type == CommandType.ADD_ITEMS
    assert with_dashes.items == [ParsedItem("綠茶", 1)]

    # 多行夾雜 *重製 / *接續 等控制指令應拒絕並提醒單獨傳送
    with_reset = parse_message("*綠茶\n*重製")
    assert with_reset.error_message is not None
    assert "單獨" in with_reset.error_message


def test_ignore_normal_chat_and_bare_star() -> None:
    assert parse_message("今天吃什麼？").command_type == CommandType.IGNORE
    assert parse_message("*").command_type == CommandType.IGNORE
    assert parse_message("   ").command_type == CommandType.IGNORE
