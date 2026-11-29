"""點餐統計與回覆訊息格式化工具。"""

from collections import OrderedDict

from app.models import BotReply, OrderRecord, PendingEntry, QuickReplyOption

CLOSED_QUICK_REPLIES = [
    QuickReplyOption(label="接續上次點單", text="*接續"),
    QuickReplyOption(label="重製並計入新點餐", text="*重製並計入"),
    QuickReplyOption(label="全部清空（不計入）", text="*重製"),
]

TERMINATED_QUICK_REPLIES = [
    QuickReplyOption(label="接續上次點單", text="*接續"),
    QuickReplyOption(label="重製清空", text="*重製"),
]


def aggregate_orders(
    records: list[OrderRecord],
) -> tuple[list[tuple[str, int, list[tuple[str, int]]]], list[str], int]:
    """將點餐紀錄彙總為：品項統計、已點餐人員名單、總份數。"""
    grouped: OrderedDict[str, list[tuple[str, int]]] = OrderedDict()
    ordered_users: OrderedDict[str, str] = OrderedDict()
    total_qty = 0

    for record in records:
        if record.quantity <= 0:
            continue
        total_qty += record.quantity
        grouped.setdefault(record.item, []).append((record.user_name, record.quantity))
        ordered_users[record.user_id] = record.user_name

    item_summaries: list[tuple[str, int, list[tuple[str, int]]]] = []
    for item_name, buyers in grouped.items():
        item_total = sum(qty for _, qty in buyers)
        item_summaries.append((item_name, item_total, buyers))

    return item_summaries, list(ordered_users.values()), total_qty


def format_order_summary_lines(records: list[OrderRecord]) -> list[str]:
    """產生品項統計與獨立已點餐人員名單的純文字行。"""
    item_summaries, user_names, total_qty = aggregate_orders(records)
    if not item_summaries:
        return ["目前尚無任何點餐紀錄。"]

    lines: list[str] = []
    for idx, (item_name, item_total, buyers) in enumerate(item_summaries, start=1):
        buyer_parts = [
            f"{name} x{qty}" if qty > 1 else name for name, qty in buyers
        ]
        lines.append(f"{idx}. {item_name} x{item_total}（{'、'.join(buyer_parts)}）")

    lines.append("")
    lines.append(f"📦 合計：{total_qty} 份")
    lines.append(f"👥 已點餐人員（共 {len(user_names)} 人）：{'、'.join(user_names)}")
    return lines


def format_active_list_reply(
    records: list[OrderRecord],
    notice: str | None = None,
) -> BotReply:
    """格式化點餐進行中的回覆訊息。"""
    _, _, total_qty = aggregate_orders(records)
    lines: list[str] = []
    if notice:
        lines.append(notice)
        lines.append("")

    if total_qty > 0:
        lines.append(f"📋 目前點餐統計（共 {total_qty} 份）")
        lines.extend(format_order_summary_lines(records))
    else:
        lines.append("目前尚無任何點餐紀錄，輸入「*餐點名稱」即可點餐。")

    return BotReply(text="\n".join(lines))


def format_terminated_reply(records: list[OrderRecord]) -> BotReply:
    """格式化輸入 ----- 終止計入後的最終統計回覆。"""
    _, _, total_qty = aggregate_orders(records)
    if total_qty == 0:
        return BotReply(
            text=(
                "⛔ 已終止點餐（目前無任何點餐紀錄）。\n"
                "若要重新開始，請選擇下方按鈕或輸入 *接續 / *重製。"
            ),
            quick_replies=TERMINATED_QUICK_REPLIES,
        )

    lines = [
        f"✅ 本輪點餐已終止，最終統計如下（共 {total_qty} 份）：",
        "",
        *format_order_summary_lines(records),
        "",
        "💡 若之後要加點或清空，可點擊下方按鈕或輸入 *接續 / *重製。",
    ]
    return BotReply(text="\n".join(lines), quick_replies=TERMINATED_QUICK_REPLIES)


def format_closed_prompt_reply(
    pending_entries: list[PendingEntry],
    notice: str | None = None,
) -> BotReply:
    """格式化在已終止狀態下收到新點餐或操作時的選擇提示。"""
    lines: list[str] = [notice or "⚠️ 目前點單已終止收單。"]
    if pending_entries:
        pending_parts: list[str] = []
        for entry in pending_entries:
            items_text = "、".join(
                f"{p.item} x{p.quantity}" if p.quantity > 1 else p.item
                for p in entry.items
            )
            pending_parts.append(f"{entry.user_name}：{items_text}")
        lines.append("已暫存待補登餐點：")
        lines.extend(f"• {part}" for part in pending_parts)
        lines.append("")
        lines.append("請選擇要「接續上次點單」，或「重製清空後計入新點餐」：")
    else:
        lines.append("請選擇要「接續上次點單」或「重製清空」：")

    return BotReply(text="\n".join(lines), quick_replies=CLOSED_QUICK_REPLIES)


def format_help_reply() -> BotReply:
    """格式化指令說明訊息。"""
    text = (
        "🍽️ 群組點餐機器人使用說明：\n"
        "• 新增點餐：輸入 *餐點名稱（例：*雞腿飯 或 *紅茶 x2）\n"
        "• 多筆點餐：可一次換行輸入多個 *餐點\n"
        "• 取消自己餐點：輸入 *取消 餐點名稱（例：*取消 紅茶）\n"
        "• 終止並輸出總表：輸入 5 個以上減號（例：-----）\n"
        "• 接續已終止的點單：輸入 *接續\n"
        "• 重製全部紀錄：輸入 *重製"
    )
    return BotReply(text=text)
