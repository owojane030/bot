"""核心點餐服務流程測試。"""

from app.repository import InMemoryOrderRepository
from app.service import OrderBotService


def test_add_aggregate_and_list_ordered_users_separately() -> None:
    service = OrderBotService(InMemoryOrderRepository())

    r1 = service.handle_message("group:g1", "u1", "小明", "*雞腿飯")
    assert r1 is not None
    assert "1. 雞腿飯 x1（小明）" in r1.text
    assert "👥 已點餐人員（共 1 人）：小明" in r1.text

    r2 = service.handle_message("group:g1", "u2", "小華", "*雞腿飯\n*紅茶 x2")
    assert r2 is not None
    assert "1. 雞腿飯 x2（小明、小華）" in r2.text
    assert "2. 紅茶 x2（小華 x2）" in r2.text
    assert "📦 合計：4 份" in r2.text
    assert "👥 已點餐人員（共 2 人）：小明、小華" in r2.text


def test_same_user_ordering_same_item_twice_shows_user_multiplier() -> None:
    service = OrderBotService(InMemoryOrderRepository())
    service.handle_message("group:g1", "u1", "小明", "*紅茶")
    r2 = service.handle_message("group:g1", "u1", "小明", "*紅茶")
    assert r2 is not None
    assert "1. 紅茶 x2（小明 x2）" in r2.text
    assert "👥 已點餐人員（共 1 人）：小明" in r2.text


def test_cancel_only_affects_sender_own_item() -> None:
    service = OrderBotService(InMemoryOrderRepository())
    service.handle_message("group:g1", "u1", "小明", "*雞腿飯")
    service.handle_message("group:g1", "u2", "小華", "*雞腿飯 x2")

    # 小美沒有點雞腿飯
    no_order = service.handle_message("group:g1", "u3", "小美", "*取消 雞腿飯")
    assert no_order is not None
    assert "沒有點「雞腿飯」" in no_order.text

    # 小華取消 1 份，剩 1 份；小明的不會被刪
    after_cancel = service.handle_message("group:g1", "u2", "小華", "*取消 雞腿飯")
    assert after_cancel is not None
    assert "1. 雞腿飯 x2（小明、小華）" in after_cancel.text

    # 小明取消自己最後 1 份後，應從已點餐人員移除
    after_u1_cancel = service.handle_message("group:g1", "u1", "小明", "*取消 雞腿飯")
    assert after_u1_cancel is not None
    assert "1. 雞腿飯 x1（小華）" in after_u1_cancel.text
    assert "👥 已點餐人員（共 1 人）：小華" in after_u1_cancel.text


def test_terminate_then_resume_or_reset_with_pending() -> None:
    service = OrderBotService(InMemoryOrderRepository())
    service.handle_message("group:g1", "u1", "小明", "*排骨飯")

    term = service.handle_message("group:g1", "u1", "小明", "-------")
    assert term is not None
    assert "已終止" in term.text
    assert "1. 排骨飯 x1（小明）" in term.text

    # 終止後輸入點餐應暫存並提示選擇接續或重製
    closed_prompt = service.handle_message("group:g1", "u2", "小華", "*紅茶 x2")
    assert closed_prompt is not None
    assert "已暫存待補登餐點" in closed_prompt.text
    assert "小華：紅茶 x2" in closed_prompt.text
    assert len(closed_prompt.quick_replies) == 3

    # 選擇接續上次點單，保留排骨飯並補登紅茶 x2
    resumed = service.handle_message("group:g1", "u2", "小華", "*接續")
    assert resumed is not None
    assert "1. 排骨飯 x1（小明）" in resumed.text
    assert "2. 紅茶 x2（小華 x2）" in resumed.text

    # 再次終止並暫存，這次選擇「重製並計入」
    service.handle_message("group:g1", "u1", "小明", "-----")
    service.handle_message("group:g1", "u3", "小美", "*綠茶")
    reset_apply = service.handle_message("group:g1", "u3", "小美", "*重製並計入")
    assert reset_apply is not None
    assert "排骨飯" not in reset_apply.text
    assert "1. 綠茶 x1（小美）" in reset_apply.text
    assert "👥 已點餐人員（共 1 人）：小美" in reset_apply.text


def test_reset_clears_everything_and_groups_are_isolated() -> None:
    service = OrderBotService(InMemoryOrderRepository())
    service.handle_message("group:g1", "u1", "小明", "*雞腿飯")
    service.handle_message("group:g2", "u2", "小華", "*牛肉麵")

    reset_reply = service.handle_message("group:g1", "u1", "小明", "*重製")
    assert reset_reply is not None
    assert "已重製清空" in reset_reply.text

    g1_term = service.handle_message("group:g1", "u1", "小明", "-----")
    assert g1_term is not None
    assert "無任何點餐紀錄" in g1_term.text

    g2_term = service.handle_message("group:g2", "u2", "小華", "-----")
    assert g2_term is not None
    assert "1. 牛肉麵 x1（小華）" in g2_term.text


def test_multiline_mixed_add_and_cancel_in_same_message() -> None:
    service = OrderBotService(InMemoryOrderRepository())
    service.handle_message("group:g1", "u1", "小明", "*紅茶")

    reply = service.handle_message("group:g1", "u1", "小明", "*綠茶\n*取消 紅茶")
    assert reply is not None
    assert "已為 小明 新增「綠茶」x1" in reply.text
    assert "已為 小明 取消「紅茶」x1" in reply.text
    assert "1. 綠茶 x1（小明）" in reply.text
    assert "取消 紅茶" not in reply.text
    assert "1. 紅茶" not in reply.text
    assert "👥 已點餐人員（共 1 人）：小明" in reply.text

    # 測試多行混用無空白 *取消 與不存在的品項
    reply2 = service.handle_message("group:g1", "u1", "小明", "*烏龍茶\n*取消綠茶\n*取消冬瓜茶")
    assert reply2 is not None
    assert "已為 小明 新增「烏龍茶」x1" in reply2.text
    assert "已為 小明 取消「綠茶」x1" in reply2.text
    assert "目前沒有點「冬瓜茶」" in reply2.text
    assert "1. 烏龍茶 x1（小明）" in reply2.text

    # 多行內混寫 *重製 不應清空現有紀錄
    mixed_reset = service.handle_message("group:g1", "u1", "小明", "*奶茶\n*重製")
    assert mixed_reset is not None
    assert "單獨" in mixed_reset.text
    term = service.handle_message("group:g1", "u1", "小明", "-----")
    assert term is not None
    assert "1. 烏龍茶 x1（小明）" in term.text
    assert "奶茶" not in term.text
