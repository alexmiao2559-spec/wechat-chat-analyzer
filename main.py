import argparse
import json
from datetime import datetime
from pathlib import Path

import analysis


MESSAGE_TYPES = {
    "text": "文本",
    "voice": "语音",
    "image": "图片",
    "video": "视频",
    "file": "链接/文件",
    "link": "链接/文件",
    "sticker": "表情",
}


def load_messages(path, self_name, peer):
    payload = json.loads(path.read_text(encoding="utf-8"))
    messages = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(messages, list) or not messages:
        raise ValueError("输入需要包含至少一条消息的 JSON 数组")

    normalized = []
    transcripts = []
    for index, item in enumerate(messages, start=1):
        sender = item["sender"]
        if sender not in {self_name, peer}:
            raise ValueError(f"第 {index} 条消息不属于指定的两位参与者")
        timestamp = int(item["timestamp"])
        local_id = int(item.get("local_id", index))
        supplied_type = str(item.get("type", "text"))
        message_type = MESSAGE_TYPES.get(supplied_type, supplied_type)
        normalized.append({
            "sender_label": analysis.SELF_NAME if sender == self_name else peer,
            "sender": analysis.SELF_NAME if sender == self_name else peer,
            "timestamp": timestamp,
            "time": datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S"),
            "local_id": local_id,
            "type": message_type,
            "content": str(item.get("content", "")),
        })
        if message_type == "语音" and item.get("transcript"):
            transcripts.append({
                "timestamp": timestamp,
                "local_id": local_id,
                "transcript": str(item["transcript"]),
            })

    normalized.sort(key=lambda item: (item["timestamp"], item["local_id"]))
    return normalized, transcripts


def main():
    parser = argparse.ArgumentParser(description="在本机分析双方同意导出的微信聊天 JSON")
    parser.add_argument("input", type=Path)
    parser.add_argument("--self-name", required=True, help="导出文件中自己的发送者名称")
    parser.add_argument("--peer", required=True, help="导出文件中另一位发送者的名称")
    parser.add_argument("--output", type=Path, default=Path("output"))
    args = parser.parse_args()
    if args.self_name == args.peer or args.peer == analysis.SELF_NAME:
        parser.error("双方需要使用不同名称，对方名称不能为「我」")

    try:
        messages, transcripts = load_messages(args.input, args.self_name, args.peer)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.exit(2, f"读取聊天记录失败：{exc}\n")

    args.output.mkdir(parents=True, exist_ok=True)
    analysis.write_csv(args.output / "messages_enriched.csv", messages)
    if transcripts:
        analysis.write_csv(args.output / "voice_transcripts.csv", transcripts)
        analysis.save_json(args.output / "voice_transcripts.json", transcripts)
    metrics, response = analysis.aggregate(
        args.output, {"chat": "双人聊天"}, messages, args.peer, "", transcripts, []
    )
    report = analysis.build_html(args.output, metrics, response)
    print(f"已分析 {metrics['message_count']} 条消息。报告位于 {report}")


if __name__ == "__main__":
    main()
