import csv

import html

import json

import re

import statistics

from collections import Counter, defaultdict

from datetime import datetime, timedelta

SELF_NAME = "我"

SELF_SENDER_ALIASES = {SELF_NAME}

def save_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

def sender_label(message, target_name):
    sender = clean_text(str(message.get("sender", "")))
    if message.get("sender_label") == SELF_NAME or sender in SELF_SENDER_ALIASES:
        return SELF_NAME
    return target_name

def clean_text(text):
    return re.sub(r"\s+", " ", text or "").strip()

STYLE_SHARE_RE = re.compile(
    r"https?://\S+|www\.\S+|"
    r"\b(?:local_id|aeskey|emoticonmd5|fromusername|appmsg|appattach|totallen|cdnthumb|msg|type|version|douyin)\b|"
    r"(?:复制打开抖音|打开抖音|抖音|小程序|网页链接)",
    re.I,
)

def style_signal_text(text):
    text = clean_text(html.unescape(str(text or "")))
    if not text:
        return ""
    text = STYLE_SHARE_RE.sub(" ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[A-Za-z0-9_./:%?=&+#-]{6,}", " ", text)
    text = clean_text(text)
    if not re.search(r"[\u4e00-\u9fffA-Za-z]", text):
        return ""
    return text

def text_length_for_style(text):
    text = style_signal_text(text)
    text = re.sub(r"https?://\S+|www\.\S+", " ", text, flags=re.I)
    text = re.sub(r"\[[^\]]{1,16}\]", " ", text)
    text = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text)
    return len(text)

def percentile(values, pct):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    idx = round((pct / 100) * (len(values) - 1))
    return values[min(len(values) - 1, max(0, idx))]

def format_duration(seconds):
    if seconds in ("", None):
        return ""
    seconds = float(seconds)
    if seconds < 60:
        return f"{seconds:.0f}秒"
    if seconds < 3600:
        return f"{seconds / 60:.1f}分钟"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}小时"
    return f"{seconds / 86400:.1f}天"

def voice_key(row):
    return f"{to_int(row.get('timestamp', ''))}:{to_int(row.get('local_id', ''))}"

def write_csv(path, rows):
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    fields = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: spreadsheet_text(value) for key, value in row.items()})


def spreadsheet_text(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\n", "\r")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value

def to_int(value, default=0):
    try:
        if value in ("", None):
            return default
        return int(float(value))
    except Exception:
        return default

def build_runs(messages, target_name):
    runs = []
    cur = None
    for m in [x for x in messages if x.get("type") != "系统"]:
        who = sender_label(m, target_name)
        ts = int(m["timestamp"])
        if cur and cur["sender"] == who:
            cur["end_ts"] = ts
            cur["end_time"] = m["time"]
            cur["count"] += 1
            cur["messages"].append(m)
        else:
            if cur:
                runs.append(cur)
            cur = {
                "sender": who,
                "start_ts": ts,
                "end_ts": ts,
                "start_time": m["time"],
                "end_time": m["time"],
                "count": 1,
                "messages": [m],
            }
    if cur:
        runs.append(cur)
    return runs

def style_metrics(messages, target_name, transcripts):
    transcripts_lookup = transcript_map(transcripts)
    stats = {}
    for who in [SELF_NAME, target_name]:
        own = [m for m in messages if sender_label(m, target_name) == who]
        signal_texts = []
        length_values = []
        for m in own:
            if m.get("type") == "文本":
                text = style_signal_text(m.get("content", ""))
            elif m.get("type") == "语音":
                text = style_signal_text(transcript_text_for_message(m, transcripts_lookup))
            else:
                text = ""
            if text:
                signal_texts.append(text)
                length = text_length_for_style(text)
                if length:
                    length_values.append(length)
        voice = sum(1 for m in own if m.get("type") == "语音")
        image = sum(1 for m in own if m.get("type") == "图片")
        video = sum(1 for m in own if m.get("type") == "视频")
        sticker = sum(1 for m in own if m.get("type") == "表情")
        file_link = sum(1 for m in own if m.get("type") == "链接/文件")
        media = image + video + sticker + file_link
        late = sum(1 for m in own if 0 <= datetime.fromtimestamp(int(m["timestamp"])).hour < 6)
        stats[who] = {
            "messages": len(own),
            "text_messages": len(signal_texts),
            "avg_text_len": round(statistics.mean(length_values), 1) if length_values else 0,
            "median_text_len": percentile(length_values, 50) or 0,
            "long_texts": sum(1 for n in length_values if n >= 80),
            "questions": sum(t.count("?") + t.count("？") for t in signal_texts),
            "exclamations": sum(t.count("!") + t.count("！") for t in signal_texts),
            "emoji_like": sum(len(re.findall(r"\[[^\]]{1,8}\]|[\U0001F300-\U0001FAFF]", t)) for t in signal_texts),
            "late_night_messages": late,
            "voice_messages": voice,
            "image_messages": image,
            "video_messages": video,
            "file_messages": file_link,
            "sticker_messages": sticker,
            "media_messages": media,
            "voice_ratio": round(voice / len(own) * 100, 1) if own else 0,
            "image_ratio": round(image / len(own) * 100, 1) if own else 0,
            "video_ratio": round(video / len(own) * 100, 1) if own else 0,
            "file_ratio": round(file_link / len(own) * 100, 1) if own else 0,
            "sticker_ratio": round(sticker / len(own) * 100, 1) if own else 0,
            "media_ratio": round(media / len(own) * 100, 1) if own else 0,
        }
    return stats

def keyword_counts(messages, target_name, transcripts):
    transcripts_lookup = transcript_map(transcripts)
    stop_words = {
        "的",
        "了",
        "啊",
        "哦",
        "嗯",
        "呀",
        "吧",
        "呢",
        "吗",
        "哈",
        "哈哈",
        "哈哈哈",
        "是",
        "我",
        "你",
        "他",
        "她",
        "它",
        "我们",
        "你们",
        "他们",
        "她们",
        "这个",
        "那个",
        "一个",
        "没有",
        "什么",
        "就是",
        "可以",
        "不是",
        "因为",
        "所以",
        "如果",
        "已经",
        "现在",
        "还是",
        "然后",
        "但是",
        "一下",
        "自己",
        "时候",
        "知道",
        "觉得",
        "比较",
        "需要",
        "可能",
        "好",
        "好的",
        "行",
        "可以",
        "收到",
        "不用",
        "不会",
        "不要",
        "这样",
        "这里",
        "那边",
        "今天",
        "明天",
        "昨天",
        "或者",
        "一样",
        "来了",
        "去了",
        "你的",
        "了么",
        "看看",
        "我看看",
        "给你",
        "我的",
    }
    stop_chars = set("的了啊哦嗯呀吧呢吗哈")
    garbage_words = {
        "语音",
        "图片",
        "链接",
        "文件",
        "聊天记录",
        "表情",
        "视频",
        "引用",
        "小程序",
        "复制",
        "打开",
        "作品",
        "抖音",
        "微信",
        "消息",
        "二维码",
        "点击",
        "当前",
        "版本",
        "不支持",
        "展示",
        "内容",
        "图文",
        "升级",
        "最新",
        "淘宝",
        "搜索",
        "直接",
        "快来与我",
        "决斗吧",
        "大战即刻开始",
        "立刻来一局",
        "撤回了一条",
        "你撤回了一条",
        "分享",
        "观看",
        "群聊",
        "小时",
        "个小时",
        "分钟",
        "记录美好生活",
        "无理由退货",
        "理由退货",
        "直播",
        "天无",
        "下方",
    }
    garbage_words.update({target_name, SELF_NAME})
    garbage_re = re.compile(
        r"https?://\S+|www\.\S+|[A-Za-z0-9_.+-]+@[A-Za-z0-9_.+-]+|"
        r"\b(?:local_id|aeskey|emoticonmd5|fromusername|appmsg|appattach|totallen|cdnthumb|msg|type|version|douyin)\b",
        re.I,
    )

    def normalize_keyword_text(text):
        text = clean_text(text or "")
        text = garbage_re.sub(" ", text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\[[^\]]{1,16}\]", " ", text)
        text = re.sub(r"[A-Za-z0-9_./:%?=&+#-]+", " ", text)
        text = re.sub(r"[^\u4e00-\u9fff]", " ", text)
        for word in garbage_words:
            text = text.replace(word, " ")
        return text

    def useful_chinese_token(token):
        if not (2 <= len(token) <= 6):
            return False
        if token in stop_words:
            return False
        if all(ch in stop_chars for ch in token):
            return False
        if len(set(token)) == 1:
            return False
        if any(word in token for word in garbage_words):
            return False
        return bool(re.fullmatch(r"[\u4e00-\u9fff]{2,6}", token))

    counters = {SELF_NAME: Counter(), target_name: Counter()}
    for m in messages:
        who = sender_label(m, target_name)
        text = clean_text(m.get("content", ""))
        if m.get("type") == "语音":
            text = transcript_text_for_message(m, transcripts_lookup)
        text = normalize_keyword_text(text)
        for token in re.findall(r"[\u4e00-\u9fff]{2,6}", text):
            if not useful_chinese_token(token):
                continue
            counters[who][token] += 1
    return {k: v.most_common(30) for k, v in counters.items()}

CLOSING_TOPIC_HINTS = [
    "好",
    "好的",
    "行",
    "可以",
    "收到",
    "明白",
    "了解",
    "嗯",
    "嗯嗯",
    "ok",
    "OK",
    "先这样",
    "就这样",
    "那就这样",
    "回头说",
    "下次说",
    "明天说",
    "改天说",
    "晚安",
    "睡了",
    "早点休息",
    "休息吧",
    "拜拜",
    "bye",
    "你忙吧",
    "先忙",
    "我先忙",
    "不用回",
    "不用回复",
    "不用管",
    "没事了",
    "没问题",
    "谢谢",
    "辛苦",
]

CONTINUATION_HINTS = [
    "但是",
    "不过",
    "还有",
    "另外",
    "然后",
    "所以",
    "要不",
    "你看",
    "你说",
    "帮我",
    "发我",
    "给我",
    "确认",
]

def transcript_map(transcripts):
    by_key = {}
    by_id = {}
    id_counts = Counter()
    for t in transcripts:
        if t.get("error"):
            continue
        key = voice_key(t)
        by_key[key] = t
        local_id = to_int(t.get("local_id", ""))
        by_id[local_id] = t
        id_counts[local_id] += 1
    duplicate_ids = {local_id for local_id, count in id_counts.items() if count > 1}
    return {"by_key": by_key, "by_id": by_id, "duplicate_ids": duplicate_ids}

def transcript_row_for_message(message, transcripts_lookup):
    key = voice_key(message)
    row = transcripts_lookup.get("by_key", {}).get(key)
    if row:
        return row
    local_id = to_int(message.get("local_id", ""))
    if local_id in transcripts_lookup.get("duplicate_ids", set()):
        return {}
    return transcripts_lookup.get("by_id", {}).get(local_id, {})

def transcript_text_for_message(message, transcripts_lookup):
    return clean_text(transcript_row_for_message(message, transcripts_lookup).get("transcript", ""))

def readable_message_text(text):
    raw = clean_text(str(text or ""))
    if not raw:
        return ""
    attr_values = []
    if "<" in raw and ">" in raw:
        for value in re.findall(
            r'\b(?:label|title|des|description|content|contentDesc|filename|fileext)="([^"]{1,180})"',
            raw,
        ):
            value = clean_text(html.unescape(value))
            if value and value not in attr_values:
                attr_values.append(value)
        stripped = re.sub(r"<[^>]+>", " ", raw)
        stripped = clean_text(html.unescape(stripped))
        stripped = re.sub(r"\bxml\s+version\s*=\s*['\"][^'\"]+['\"]", " ", stripped, flags=re.I)
        stripped = clean_text(stripped)
        pieces = attr_values[:4]
        if stripped and not stripped.startswith("xml version"):
            pieces.append(stripped)
        merged = clean_text(" | ".join(p for p in pieces if p))
        return merged or "[XML消息]"
    return raw

def message_content_for_analysis(message, transcripts_by_id):
    text = readable_message_text(message.get("content", ""))
    local_id = message.get("local_id")
    if local_id not in ("", None):
        voice_text = transcript_text_for_message(message, transcripts_by_id)
        if voice_text:
            text = clean_text(f"{text} {voice_text}")
    return text

def run_sample(run, transcripts_by_id, limit=160):
    parts = [message_content_for_analysis(m, transcripts_by_id) for m in run["messages"][:4]]
    sample = " | ".join(p for p in parts if p)
    return sample[:limit]

def run_last_text(run, transcripts_by_id):
    for message in reversed(run["messages"]):
        text = message_content_for_analysis(message, transcripts_by_id)
        if clean_text(text):
            return clean_text(text)
    return ""

def normalize_for_rule(text):
    return re.sub(r"[\s\[\]。！？?!,.，、~～:：;；'\"“”‘’（）()]+", "", clean_text(text))

def is_topic_closing_run(run, transcripts_by_id):
    sample = run_sample(run, transcripts_by_id, limit=260)
    last = run_last_text(run, transcripts_by_id)
    if not last:
        return False, ""
    if is_question_or_request(sample):
        return False, ""
    if any(hint in sample for hint in CONTINUATION_HINTS):
        return False, ""
    compact = normalize_for_rule(last)
    closing_norms = {normalize_for_rule(h) for h in CLOSING_TOPIC_HINTS}
    if compact in closing_norms:
        return True, last[:80]
    if len(compact) <= 14 and any(h in compact for h in closing_norms):
        return True, last[:80]
    if any(hint in last for hint in ["不用回", "不用回复", "你忙吧", "先这样", "那就这样", "回头说", "晚安", "早点休息"]):
        return True, last[:80]
    return False, ""

def is_question_or_request(text):
    text = clean_text(text)
    if not text:
        return False
    if any(mark in text for mark in ["?", "？"]):
        return True
    request_hints = [
        "在吗",
        "能不能",
        "可不可以",
        "要不要",
        "需要你",
        "麻烦",
        "帮我",
        "回我",
        "发我",
        "给我",
        "确认",
        "看下",
        "联系下",
        "处理下",
        "拉你么",
        "可以吗",
        "行吗",
        "好吗",
        "要吗",
    ]
    if any(hint in text for hint in request_hints):
        return True
    if re.search(r"(为什么|什么时候|哪里|哪[个里]|咋办|咋弄|怎么办|是不是|是否|可否|行不行|靠谱不|啥情况)", text):
        return True
    if (
        re.search(r"(^|[\s|｜])(谁|哪位).{0,12}(负责|联系|处理|对接|去|来|有|知道|能|可以)", text)
        and not re.search(r"(不说是谁|不知道是谁|知道是谁|谁懂)", text)
    ):
        return True
    if re.search(r"(吗|嘛|么)(?:\s|$|[|｜])", text) and not re.search(r"(怎么滴|怎么着)", text):
        return True
    if re.search(r"(你呢|我呢|在哪呢|哪里呢|哪儿呢|啥呢|什么呢|怎么呢|为什么呢|谁呢)(?:\s|$|[|｜])", text):
        return True
    if re.search(r"(?<!再)怎么(?!滴|着).{0,20}(办|弄|做|处理|走|填|搞|联系|安排|操作|说|讲|发|回|响)", text):
        return True
    return False

def delay_tier(delay, responded, instant_sec, reply_sec, legacy_sec):
    if not responded:
        return "no_later_reply"
    if delay <= instant_sec:
        return "within_instant"
    if delay <= reply_sec:
        return "late_but_within_30m"
    if delay <= legacy_sec:
        return "over_30m_under_24h"
    return "over_24h"

def daytime_delay_seconds(start_ts, end_ts):
    if start_ts in ("", None) or end_ts in ("", None):
        return None
    start = datetime.fromtimestamp(int(start_ts))
    end = datetime.fromtimestamp(int(end_ts))
    if end <= start:
        return 0
    cursor = start
    seconds = 0
    while cursor < end:
        next_hour = (cursor.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        segment_end = min(end, next_hour)
        if not (0 <= cursor.hour < 7):
            seconds += int((segment_end - cursor).total_seconds())
        cursor = segment_end
    return seconds

def response_stats(
    out_dir,
    messages,
    target_name,
    transcripts=None,
    instant_minutes=5,
    reply_minutes=30,
    legacy_hours=24,
    topic_gap_hours=6,
):
    transcripts_by_id = transcript_map(transcripts or [])
    runs = build_runs(messages, target_name)
    instant_sec = max(1, int(instant_minutes * 60))
    reply_sec = max(1, int(reply_minutes * 60))
    legacy_sec = max(1, int(legacy_hours * 3600))
    topic_gap_sec = max(1, int(topic_gap_hours * 3600))

    delays_by_responder = defaultdict(list)
    tier_counts = defaultdict(Counter)
    not_immediate = Counter()
    timeout_window = Counter()
    timeout_24h = Counter()
    no_reply = Counter()
    closed_topic = Counter()
    prompt_unanswered = Counter()
    needs_response = Counter()
    all_events = []
    over_window_events = []
    over_24h_events = []
    prompt_events = []

    for i, run in enumerate(runs):
        next_run = runs[i + 1] if i + 1 < len(runs) else None
        responded = bool(next_run and next_run["sender"] != run["sender"])
        delay = next_run["start_ts"] - run["end_ts"] if responded else None
        counted_delay = daytime_delay_seconds(run["end_ts"], next_run["start_ts"]) if responded else None
        sample = run_sample(run, transcripts_by_id)
        next_sample = run_sample(next_run, transcripts_by_id) if next_run else ""
        is_closed, closure_reason = is_topic_closing_run(run, transcripts_by_id)

        if is_closed:
            closed_topic[run["sender"]] += 1
            tier = "closed_topic"
        elif responded:
            delays_by_responder[next_run["sender"]].append(delay)
            tier = delay_tier(counted_delay if counted_delay is not None else delay or 0, responded, instant_sec, reply_sec, legacy_sec)
        else:
            no_reply[run["sender"]] += 1
            tier = delay_tier(delay or 0, responded, instant_sec, reply_sec, legacy_sec)

        tier_counts[run["sender"]][tier] += 1
        if not is_closed and tier not in {"within_instant"}:
            not_immediate[run["sender"]] += 1
        if not is_closed and tier in {"over_30m_under_24h", "over_24h", "no_later_reply"}:
            timeout_window[run["sender"]] += 1
        if not is_closed and tier in {"over_24h", "no_later_reply"}:
            timeout_24h[run["sender"]] += 1

        prompt_like = (not is_closed) and is_question_or_request(sample)
        if prompt_like:
            needs_response[run["sender"]] += 1
        possible_no_direct_response = bool(
            not is_closed
            and prompt_like
            and tier in {"over_30m_under_24h", "over_24h", "no_later_reply"}
        )
        if possible_no_direct_response:
            prompt_unanswered[run["sender"]] += 1

        event = {
            "sender": run["sender"],
            "start_time": run["start_time"],
            "end_time": run["end_time"],
            "message_count": run["count"],
            "prompt_like": "yes" if prompt_like else "",
            "next_responder": next_run["sender"] if responded else "",
            "next_reply_time": next_run["start_time"] if responded else "",
            "reply_delay": format_duration(delay) if responded else "no later reply",
            "reply_delay_sec": delay if responded else "",
            "counted_reply_delay": format_duration(counted_delay) if responded else "",
            "counted_reply_delay_sec": counted_delay if responded else "",
            "night_0_7_excluded": "yes" if responded and counted_delay is not None and counted_delay != delay else "",
            "reply_tier": tier,
            "closed_topic": "yes" if is_closed else "",
            "closure_reason": closure_reason,
            "possible_no_direct_response": "yes" if possible_no_direct_response else "",
            "sample": sample,
            "next_sample": next_sample,
        }
        all_events.append(event)
        if not is_closed and tier in {"over_30m_under_24h", "over_24h", "no_later_reply"}:
            over_window_events.append(event)
        if not is_closed and tier in {"over_24h", "no_later_reply"}:
            over_24h_events.append(event)
        if possible_no_direct_response:
            prompt_events.append(event)

    write_csv(out_dir / "response_events.csv", all_events)
    write_csv(out_dir / "unanswered_over30m.csv", over_window_events)
    write_csv(out_dir / "unanswered_over24h.csv", over_24h_events)
    write_csv(out_dir / "unanswered_prompts.csv", prompt_events)
    return {
        "events": over_window_events,
        "legacy_events": over_24h_events,
        "prompt_events": prompt_events,
        "all_events": all_events,
        "timeout": dict(timeout_24h),
        "timeout_window": dict(timeout_window),
        "not_immediate": dict(not_immediate),
        "closed_topic": dict(closed_topic),
        "prompt_unanswered": dict(prompt_unanswered),
        "needs_response": dict(needs_response),
        "tier_counts": {k: dict(v) for k, v in tier_counts.items()},
        "no_reply": dict(no_reply),
        "delays_by_responder": dict(delays_by_responder),
        "windows": {
            "instant_minutes": instant_minutes,
            "reply_minutes": reply_minutes,
            "legacy_hours": legacy_hours,
            "topic_gap_hours": topic_gap_hours,
        },
    }

def pct(value, total):
    return round(value / total * 100, 1) if total else 0

def compact_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:g}"

def relation_level_from_balance(share):
    if share < 42:
        return "对方发言明显更少"
    if share > 58:
        return "对方发言明显更多"
    return "双方发言量接近"

def build_person_reading(person, other, metrics):
    style = metrics["style"].get(person, {})
    other_style = metrics["style"].get(other, {})
    sent = metrics["by_sender"].get(person, 0)
    total = metrics["message_count"]
    initiators = metrics.get("initiators_after_6h_gap", {}).get(person, 0)
    other_initiators = metrics.get("initiators_after_6h_gap", {}).get(other, 0)
    tiers = metrics["response"].get("reply_tiers_by_sender", {}).get(person, {})
    timeout_as_sender = metrics["response"].get("timeout_over_reply_window", {}).get(person, 0)
    prompt_miss_as_responder = metrics["response"].get("prompt_unanswered_by_sender", {}).get(other, 0)
    needs_response_as_responder = metrics["response"].get("needs_response_by_sender", {}).get(other, 0)
    read_no_reply_rate = pct(prompt_miss_as_responder, needs_response_as_responder)
    signals = []
    if sent:
        signals.append(f"发言占比 {pct(sent, total)}%")
    if initiators > other_initiators * 1.15:
        signals.append("长间隔后主动开启对话更多")
    elif initiators < other_initiators * 0.85:
        signals.append("长间隔后主动开启对话更少")
    else:
        signals.append("长间隔后重启对话次数接近")
    if style.get("avg_text_len", 0) > other_style.get("avg_text_len", 0) * 1.15:
        signals.append("单条文字更长，解释/展开倾向更强")
    elif style.get("avg_text_len", 0) < other_style.get("avg_text_len", 0) * 0.85:
        signals.append("单条文字更短，更偏短句/即时反馈")
    if style.get("voice_ratio", 0) >= other_style.get("voice_ratio", 0) + 1:
        signals.append(f"语音占比更高（{style.get('voice_ratio', 0)}%）")
    if style.get("media_ratio", 0) >= other_style.get("media_ratio", 0) + 1:
        signals.append(f"图片/视频/表情占比更高（{style.get('media_ratio', 0)}%）")
    if style.get("questions", 0) > other_style.get("questions", 0) * 1.1:
        signals.append("提问更多，推进话题/确认需求更明显")
    if needs_response_as_responder:
        signals.append(
            f"作为回应方未见及时回复 {prompt_miss_as_responder}/{needs_response_as_responder} 段（{read_no_reply_rate}%）"
        )
    if timeout_as_sender:
        signals.append(f"自己发起后出现长间隔辅助记录 {timeout_as_sender} 段")
    if tiers:
        signals.append(
            "回应分层: "
            + ", ".join(f"{k}={v}" for k, v in tiers.items())
        )
    return {
        "person": person,
        "behavior_signals": signals,
        "reading": "这是基于聊天行为的沟通画像；Big Five、MBTI 和元素标签只能作为表达类比，需要结合关键上下文和原始语音复核。",
    }

def build_analysis_payload(metrics, resp, target_name):
    total = metrics["message_count"]
    self_count = metrics["by_sender"].get(SELF_NAME, 0)
    target_count = metrics["by_sender"].get(target_name, 0)
    target_share = pct(target_count, total)
    med = metrics["response"].get("median_response_sec_by_responder", {})
    p90 = metrics["response"].get("p90_response_sec_by_responder", {})
    response_window = metrics["response"].get("reply_windows", {})
    prompt_miss = metrics["response"].get("prompt_unanswered_by_sender", {})
    needs_response = metrics["response"].get("needs_response_by_sender", {})
    read_no_reply_as_responder = {
        SELF_NAME: prompt_miss.get(target_name, 0),
        target_name: prompt_miss.get(SELF_NAME, 0),
    }
    needs_response_as_responder = {
        SELF_NAME: needs_response.get(target_name, 0),
        target_name: needs_response.get(SELF_NAME, 0),
    }
    read_no_reply_rates = {
        person: pct(read_no_reply_as_responder.get(person, 0), needs_response_as_responder.get(person, 0))
        for person in [SELF_NAME, target_name]
    }
    analysis = {
        "framework": [
            "先看轮次和时间线：谁开启话题、谁结束话题、间隔多长。",
            "再看回应质量：对方明确提问、请求或确认后，回应方是否在30分钟内承接。",
            "再看表达方式：长短句、提问、感叹、表情/图片/语音、深夜交流、连续补充。",
            "最后做风格类比：Big Five、MBTI、星座元素可以让表达更生动，但只当类比，不当诊断或真实已读。",
        ],
        "summary": [
            f"发言量结构：{relation_level_from_balance(target_share)}；{SELF_NAME} {self_count} 条，{target_name} {target_count} 条。",
            f"活跃天数：{SELF_NAME} {metrics['active_days'].get(SELF_NAME, 0)} 天，{target_name} {metrics['active_days'].get(target_name, 0)} 天。",
            f"未见及时回复主口径是需回应话题未承接；普通30分钟长间隔只作为辅助口径，24小时只保留为严重滞后口径。",
            f"{target_name} 回 {SELF_NAME} 的中位间隔 {format_duration(med.get(target_name))}，P90 {format_duration(p90.get(target_name))}；{SELF_NAME} 回 {target_name} 的中位间隔 {format_duration(med.get(SELF_NAME))}，P90 {format_duration(p90.get(SELF_NAME))}。",
        ],
        "response_interpretation": [
            f"未见及时回复：{SELF_NAME} {read_no_reply_as_responder.get(SELF_NAME, 0)} 次（{read_no_reply_rates.get(SELF_NAME, 0)}%），{target_name} {read_no_reply_as_responder.get(target_name, 0)} 次（{read_no_reply_rates.get(target_name, 0)}%）；分母为需回应话题数。",
            f"超过 {compact_number(response_window.get('reply_minutes', 30))} 分钟未回复（不含夜间 0:00-7:00）：{SELF_NAME} 发起后 {metrics['response'].get('timeout_over_reply_window', {}).get(SELF_NAME, 0)} 段；{target_name} 发起后 {metrics['response'].get('timeout_over_reply_window', {}).get(target_name, 0)} 段。",
            f"严重滞后辅助口径：{SELF_NAME} 发起 {metrics['response'].get('timeout_over24h', {}).get(SELF_NAME, 0)} 段，{target_name} 发起 {metrics['response'].get('timeout_over24h', {}).get(target_name, 0)} 段。",
        ],
        "person_profiles": [
            build_person_reading(SELF_NAME, target_name, metrics),
            build_person_reading(target_name, SELF_NAME, metrics),
        ],
        "relationship_reading": [
            "如果双方发言量、活跃天数和长间隔后重启对话都接近，说明互动不是单纯单向输出；如果某一方明显更多，则要回到样本看是主动投入、解释压力，还是追问得不到回应。",
            "语音、深夜消息、连续多月高频互动通常说明关系里存在较高即时性和私人性；但它只能说明互动强度，不能直接证明关系性质。",
            "未见及时回复结论应重点读 `unanswered_prompts.csv` 和 `response_events.csv` 的样本；`unanswered_over30m.csv` 用于查看长间隔。",
            "报告中的 Big Five、MBTI、星座元素应写成“沟通风格像什么”，优先使用已知标签，再用聊天行为校验，避免写成真实人格诊断。",
        ],
        "manual_review_files": [
            "response_events.csv",
            "unanswered_over30m.csv",
            "unanswered_prompts.csv",
            "messages_enriched.csv",
            "voice_transcripts.csv",
        ],
    }
    analysis["response_interpretation"].append(
        f"话题最后一句已明显结束的轮次已从未回统计剔除：{SELF_NAME} {metrics['response'].get('closed_topic_by_sender', {}).get(SELF_NAME, 0)} 段，{target_name} {metrics['response'].get('closed_topic_by_sender', {}).get(target_name, 0)} 段。"
    )
    return analysis

def write_conversation_analysis(out_dir, analysis):
    save_json(out_dir / "conversation_analysis.json", analysis)
    lines = ["# Conversation Analysis", ""]
    for title, key in [
        ("分析方法", "framework"),
        ("摘要", "summary"),
        ("回应/未回应解释", "response_interpretation"),
        ("关系动态", "relationship_reading"),
        ("人工复核文件", "manual_review_files"),
    ]:
        lines += [f"## {title}", ""]
        for item in analysis.get(key, []):
            lines.append(f"- {item}")
        lines.append("")
    lines += ["## 沟通画像", ""]
    for profile in analysis.get("person_profiles", []):
        lines += [f"### {profile['person']}", ""]
        for signal in profile.get("behavior_signals", []):
            lines.append(f"- {signal}")
        lines.append(f"- {profile.get('reading', '')}")
        lines.append("")
    path = out_dir / "conversation_analysis.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path

def aggregate(
    out_dir,
    raw,
    messages,
    target_name,
    wxid,
    transcripts,
    voice_manifest,
    instant_minutes=5,
    reply_minutes=30,
    topic_gap_hours=6,
):
    by_sender = Counter(sender_label(m, target_name) for m in messages)
    by_type = Counter(m.get("type", "") for m in messages)
    by_source = Counter(m.get("source_account", "") for m in messages if m.get("source_account"))
    active_days = defaultdict(set)
    monthly = defaultdict(Counter)
    daily = defaultdict(Counter)
    daily_type = defaultdict(Counter)
    hourly = defaultdict(Counter)
    initiators = Counter()
    last_ts = None
    for m in messages:
        who = sender_label(m, target_name)
        ts = int(m["timestamp"])
        dt = datetime.fromtimestamp(ts)
        active_days[who].add(dt.date().isoformat())
        monthly[dt.strftime("%Y-%m")][who] += 1
        day = dt.date().isoformat()
        daily[day][who] += 1
        daily_type[day][m.get("type", "")] += 1
        hourly[who][dt.hour] += 1
        if last_ts is None or ts - last_ts > 6 * 3600:
            initiators[who] += 1
        last_ts = ts

    resp = response_stats(
        out_dir,
        messages,
        target_name,
        transcripts=transcripts,
        instant_minutes=instant_minutes,
        reply_minutes=reply_minutes,
        topic_gap_hours=topic_gap_hours,
    )
    style = style_metrics(messages, target_name, transcripts)
    durations = [float(r["duration_sec"]) for r in voice_manifest if r.get("duration_sec") not in {"", None}]
    trans_processed = [t for t in transcripts if not t.get("error")]
    trans_ok = [t for t in trans_processed if t.get("transcript")]
    trans_errors = [t for t in transcripts if t.get("error")]
    metrics = {
        "chat": raw.get("chat", target_name),
        "nickname": target_name,
        "wxid": wxid,
        "message_count": len(messages),
        "first_time": messages[0]["time"] if messages else "",
        "last_time": messages[-1]["time"] if messages else "",
        "by_sender": dict(by_sender),
        "source_accounts": dict(by_source),
        "active_days": {k: len(v) for k, v in active_days.items()},
        "by_type": dict(by_type),
        "monthly": {k: dict(v) for k, v in sorted(monthly.items())},
        "daily": {k: dict(v) for k, v in sorted(daily.items())},
        "daily_type": {k: dict(v) for k, v in sorted(daily_type.items())},
        "hourly": {k: dict(v) for k, v in hourly.items()},
        "initiators_after_6h_gap": dict(initiators),
        "response": {
            "reply_windows": resp["windows"],
            "not_immediate_by_sender": resp["not_immediate"],
            "timeout_over_reply_window": resp["timeout_window"],
            "timeout_over24h": resp["timeout"],
            "closed_topic_by_sender": resp["closed_topic"],
            "prompt_unanswered_by_sender": resp["prompt_unanswered"],
            "needs_response_by_sender": resp["needs_response"],
            "reply_tiers_by_sender": resp["tier_counts"],
            "no_reply_runs": resp["no_reply"],
            "median_response_sec_by_responder": {k: percentile(v, 50) for k, v in resp["delays_by_responder"].items()},
            "p90_response_sec_by_responder": {k: percentile(v, 90) for k, v in resp["delays_by_responder"].items()},
        },
        "voice": {
            "message_count": by_type.get("语音", 0),
            "exported": len(voice_manifest),
            "converted_wav": sum(1 for r in voice_manifest if r.get("wav")),
            "transcribed": len(trans_processed),
            "text_nonempty": len(trans_ok),
            "transcription_errors": len(trans_errors),
            "duration_total_sec": round(sum(durations), 1),
            "duration_median_sec": round(percentile(durations, 50) or 0, 1),
        },
        "style": style,
        "keywords": keyword_counts(messages, target_name, transcripts),
    }
    metrics["behavior_dashboard"] = build_behavior_dashboard(metrics, target_name)
    analysis = build_analysis_payload(metrics, resp, target_name)
    metrics["analysis"] = analysis
    write_conversation_analysis(out_dir, analysis)
    save_json(out_dir / "metrics.json", metrics)
    return metrics, resp

def html_table(rows, headers):
    out = ["<table><thead><tr>"]
    out += [f"<th>{html.escape(h)}</th>" for h in headers]
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        out += [f"<td>{html.escape(str(row.get(h, '')))}</td>" for h in headers]
        out.append("</tr>")
    out.append("</tbody></table>")
    return "\n".join(out)

def clamp(value, low=0, high=100):
    return max(low, min(high, value))

def score_from_pair(value, other, default=50):
    total = float(value or 0) + float(other or 0)
    if total <= 0:
        return default
    return round(clamp((float(value or 0) / total) * 100), 1)

def response_speed_score(seconds):
    if seconds in ("", None):
        return 40
    seconds = float(seconds)
    if seconds <= 60:
        return 96
    if seconds <= 5 * 60:
        return 86
    if seconds <= 30 * 60:
        return 70
    if seconds <= 6 * 3600:
        return 48
    if seconds <= 24 * 3600:
        return 32
    return 18

def score_bar(label, score, detail, color="#2563eb"):
    score = clamp(float(score))
    return (
        '<div class="score-row">'
        f'<div class="score-top"><span>{html.escape(label)}</span><b>{score:.0f} 分（{score:.0f}%）</b></div>'
        '<div class="score-track">'
        f'<div class="score-fill" style="width:{score:.1f}%;background:{color}"></div>'
        '</div>'
        f'<div class="score-detail">{html.escape(str(detail))}</div>'
        '</div>'
    )

def profile_card(person, profile, color):
    scores = "".join(score_bar(d["name"], d["score"], d["detail"], color) for d in profile["dimensions"])
    kpis = "".join(
        f'<div class="mini"><span>{html.escape(k)}</span><b>{html.escape(str(v))}</b></div>'
        for k, v in profile["kpis"]
    )
    tags = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in profile["tags"])
    return (
        '<div class="profile-card">'
        f'<h3>{html.escape(person)}</h3>'
        f'<div class="mini-grid">{kpis}</div>'
        f'<div class="tags">{tags}</div>'
        f'{scores}'
        '</div>'
    )

def relationship_card(title, value, detail):
    return (
        '<div class="rel-card">'
        f'<div class="rel-title">{html.escape(title)}</div>'
        f'<div class="rel-value">{html.escape(str(value))}</div>'
        f'<div class="rel-detail">{html.escape(str(detail))}</div>'
        '</div>'
    )

def behavior_keyword_card(label, winner, stat, detail):
    return (
        '<div class="keyword-card">'
        f'<div class="keyword-label">{html.escape(label)}</div>'
        f'<div class="keyword-winner">{html.escape(str(winner))}</div>'
        f'<div class="keyword-stat">{html.escape(str(stat))}</div>'
        f'<div class="keyword-detail">{html.escape(str(detail))}</div>'
        '</div>'
    )

def behavior_lens_card(title, headline, detail, evidence):
    return (
        '<div class="lens-card">'
        f'<div class="lens-title">{html.escape(title)}</div>'
        f'<div class="lens-headline">{html.escape(str(headline))}</div>'
        f'<div class="lens-detail">{html.escape(str(detail))}</div>'
        f'<div class="lens-evidence">{html.escape(str(evidence))}</div>'
        '</div>'
    )

def communication_analogy(person, other, metrics, read_rates):
    style = metrics["style"].get(person, {})
    other_style = metrics["style"].get(other, {})
    initiators = metrics.get("initiators_after_6h_gap", {})
    med = metrics["response"].get("median_response_sec_by_responder", {})
    own_expr = style.get("emoji_like", 0) + style.get("exclamations", 0)
    other_expr = other_style.get("emoji_like", 0) + other_style.get("exclamations", 0)

    init_score = score_from_pair(initiators.get(person, 0), initiators.get(other, 0))
    msg_score = score_from_pair(style.get("messages", 0), other_style.get("messages", 0))
    voice_score = score_from_pair(style.get("voice_messages", 0), other_style.get("voice_messages", 0))
    expr_score = score_from_pair(own_expr, other_expr)
    question_score = score_from_pair(style.get("questions", 0), other_style.get("questions", 0))
    avg_len_score = score_from_pair(style.get("avg_text_len", 0), other_style.get("avg_text_len", 0))
    long_score = score_from_pair(style.get("long_texts", 0), other_style.get("long_texts", 0))
    media_score = score_from_pair(style.get("media_messages", 0), other_style.get("media_messages", 0))
    late_score = score_from_pair(style.get("late_night_messages", 0), other_style.get("late_night_messages", 0))
    response_stability = score_from_pair(
        response_speed_score(med.get(person)) + max(0, 100 - read_rates.get(person, 0) * 10),
        response_speed_score(med.get(other)) + max(0, 100 - read_rates.get(other, 0) * 10),
    )

    e_score = 50 + (init_score - 50) * 0.35 + (msg_score - 50) * 0.20 + (voice_score - 50) * 0.20 + (expr_score - 50) * 0.25
    n_score = 50 + (question_score - 50) * 0.35 + (avg_len_score - 50) * 0.30 + (media_score - 50) * 0.20 + (long_score - 50) * 0.15
    t_score = 50 + (long_score - 50) * 0.40 + (question_score - 50) * 0.20 + (avg_len_score - 50) * 0.20 - (expr_score - 50) * 0.20
    j_score = 50 + (response_stability - 50) * 0.45 + (init_score - 50) * 0.25 + (long_score - 50) * 0.20 - (question_score - 50) * 0.10

    def axis_char(score, high, low):
        return high if score >= 50 else low

    def cautious_axis(score, high, low):
        if abs(score - 50) < 7:
            return "?"
        return axis_char(score, high, low)

    mbti = "".join([
        cautious_axis(e_score, "E", "I"),
        cautious_axis(n_score, "N", "S"),
        cautious_axis(t_score, "T", "F"),
        cautious_axis(j_score, "J", "P"),
    ])

    fire_score = 50 + (init_score - 50) * 0.45 + (expr_score - 50) * 0.30 + (voice_score - 50) * 0.25
    air_score = 50 + (question_score - 50) * 0.40 + (avg_len_score - 50) * 0.35 + (media_score - 50) * 0.25
    water_score = 50 + (expr_score - 50) * 0.45 + (voice_score - 50) * 0.30 + (late_score - 50) * 0.25
    earth_score = 50 + (long_score - 50) * 0.45 + (response_stability - 50) * 0.35 - (media_score - 50) * 0.20
    element_scores = {
        "火象": fire_score,
        "风象": air_score,
        "水象": water_score,
        "土象": earth_score,
    }
    ranked_elements = sorted(element_scores.items(), key=lambda item: item[1], reverse=True)
    element = ranked_elements[0][0]
    second_element, second_score = ranked_elements[1]
    element_delta = abs(element_scores[element] - 50)
    mbti_delta = min(abs(e_score - 50), abs(n_score - 50), abs(t_score - 50), abs(j_score - 50))

    def confidence(delta):
        if delta >= 12:
            return "中"
        if delta >= 7:
            return "偏低"
        return "低"

    if element_scores[element] - second_score < 5:
        element_label = f"{element}/{second_element}混合"
    elif confidence(element_delta) == "低":
        element_label = f"{element}倾向"
    else:
        likely_sign = {
            "火象": "偏狮子/白羊",
            "风象": "偏双子/水瓶",
            "水象": "偏巨蟹/双鱼",
            "土象": "偏摩羯/金牛",
        }.get(element, "不足以细分")
        element_label = f"{element}{likely_sign}"

    traits = []
    if init_score >= 55:
        traits.append("主动推进")
    if question_score >= 55:
        traits.append("提问和信息交换密集")
    if long_score >= 55 or avg_len_score >= 55:
        traits.append("解释/展开较多")
    if expr_score >= 55:
        traits.append("情绪表达外显")
    if response_stability >= 55:
        traits.append("承接稳定")
    if read_rates.get(person, 0) > read_rates.get(other, 0):
        traits.append("承接波动")
    if not traits:
        traits.append("各项指标接近")

    evidence = (
        f"主动发起 {initiators.get(person, 0)}；提问 {style.get('questions', 0)}；"
        f"平均字数 {style.get('avg_text_len', 0)}；语音 {style.get('voice_ratio', 0)}%；"
        f"表情/感叹 {own_expr}；通常回复 {format_duration(med.get(person))}；"
        f"未见及时回复占比 {read_rates.get(person, 0)}%。"
    )
    headline = f"{element_label} / MBTI 倾向 {mbti}"
    detail = (
        f"星座元素置信度{confidence(element_delta)}，MBTI 置信度{confidence(mbti_delta)}；"
        f"主要依据：{'、'.join(traits[:4])}。"
    )
    return {
        "title": person,
        "headline": headline,
        "detail": detail,
        "evidence": evidence,
    }

def winner_pair(label, left_name, left_value, right_name, right_value, detail):
    if left_value >= right_value:
        return {
            "label": label,
            "winner": left_name,
            "stat": f"{left_value} vs {right_value}",
            "detail": detail,
        }
    return {
        "label": label,
        "winner": right_name,
        "stat": f"{right_value} vs {left_value}",
        "detail": detail,
    }

def build_behavior_dashboard(metrics, target_name):
    people = [SELF_NAME, target_name]
    initiators = metrics.get("initiators_after_6h_gap", {})
    med = metrics["response"].get("median_response_sec_by_responder", {})
    over30 = metrics["response"].get("timeout_over_reply_window", {})
    prompt_miss = metrics["response"].get("prompt_unanswered_by_sender", {})
    needs_response = metrics["response"].get("needs_response_by_sender", {})
    tiers = metrics["response"].get("reply_tiers_by_sender", {})
    def non_closed_run_total(sender):
        return sum(int(v) for k, v in tiers.get(sender, {}).items() if k != "closed_topic") or 1

    long_wait_as_responder = {
        SELF_NAME: over30.get(target_name, 0),
        target_name: over30.get(SELF_NAME, 0),
    }
    read_no_reply_as_responder = {
        SELF_NAME: prompt_miss.get(target_name, 0),
        target_name: prompt_miss.get(SELF_NAME, 0),
    }
    prompt_miss_as_responder = dict(read_no_reply_as_responder)
    responder_totals = {
        SELF_NAME: needs_response.get(target_name, 0) or non_closed_run_total(target_name),
        target_name: needs_response.get(SELF_NAME, 0) or non_closed_run_total(SELF_NAME),
    }
    no_reply_rates = {
        person: pct(read_no_reply_as_responder.get(person, 0), responder_totals.get(person, 1))
        for person in people
    }
    profiles = {}
    for person in people:
        other = target_name if person == SELF_NAME else SELF_NAME
        style = metrics["style"].get(person, {})
        other_style = metrics["style"].get(other, {})
        messages = metrics["by_sender"].get(person, 0)
        run_total = responder_totals.get(person, 1)
        not_timely = read_no_reply_as_responder.get(person, 0)
        prompt_count = prompt_miss_as_responder.get(person, 0)
        expressive_rate = (
            (style.get("emoji_like", 0) + style.get("exclamations", 0))
            / max(1, style.get("text_messages", 0))
        )
        other_expressive_rate = (
            (other_style.get("emoji_like", 0) + other_style.get("exclamations", 0))
            / max(1, other_style.get("text_messages", 0))
        )
        question_rate = style.get("questions", 0) / max(1, style.get("messages", 0))
        other_question_rate = other_style.get("questions", 0) / max(1, other_style.get("messages", 0))
        media_rich = style.get("voice_ratio", 0) + style.get("media_ratio", 0)
        other_media_rich = other_style.get("voice_ratio", 0) + other_style.get("media_ratio", 0)
        dimensions = [
            {
                "name": "主动发起",
                "score": score_from_pair(initiators.get(person, 0), initiators.get(other, 0)),
                "detail": f"{initiators.get(person, 0)} 次长间隔后主动发起",
            },
            {
                "name": "回应速度",
                "score": response_speed_score(med.get(person)),
                "detail": f"作为回应方中位 {format_duration(med.get(person))}",
            },
            {
                "name": "表达展开",
                "score": score_from_pair(style.get("avg_text_len", 0), other_style.get("avg_text_len", 0)),
                "detail": f"均字 {style.get('avg_text_len', 0)} / 长消息 {style.get('long_texts', 0)}",
            },
            {
                "name": "提问推进",
                "score": score_from_pair(question_rate, other_question_rate),
                "detail": f"问句/确认 {style.get('questions', 0)}",
            },
            {
                "name": "媒介丰富",
                "score": score_from_pair(media_rich, other_media_rich),
                "detail": f"语音 {style.get('voice_ratio', 0)}% / 媒体 {style.get('media_ratio', 0)}%",
            },
            {
                "name": "情绪外显",
                "score": score_from_pair(expressive_rate, other_expressive_rate),
                "detail": f"表情/感叹 {style.get('emoji_like', 0) + style.get('exclamations', 0)}",
            },
        ]
        tags = []
        if initiators.get(person, 0) > initiators.get(other, 0) * 1.15:
            tags.append("更主动开场")
        if style.get("avg_text_len", 0) > other_style.get("avg_text_len", 0) * 1.15:
            tags.append("解释/展开更多")
        elif style.get("avg_text_len", 0) < other_style.get("avg_text_len", 0) * 0.85:
            tags.append("短句反馈更多")
        if question_rate > other_question_rate * 1.15:
            tags.append("更常推进确认")
        if media_rich > other_media_rich * 1.1:
            tags.append("更依赖语音/媒体")
        if not tags:
            tags.append("互动指标接近")
        profiles[person] = {
            "dimensions": dimensions,
            "tags": tags,
            "kpis": [
                ("消息", messages),
                ("未见及时回复次数", not_timely),
                ("未见及时回复占比", f"{pct(not_timely, run_total)}%"),
                ("通常回复", format_duration(med.get(person))),
            ],
        }

    total = metrics["message_count"]
    self_count = metrics["by_sender"].get(SELF_NAME, 0)
    target_count = metrics["by_sender"].get(target_name, 0)
    over30_total = sum(over30.values())
    prompt_total = sum(prompt_miss.values())
    closed_total = sum(metrics["response"].get("closed_topic_by_sender", {}).values())
    voice = metrics.get("voice", {})
    style = metrics.get("style", {})
    self_style = style.get(SELF_NAME, {})
    target_style = style.get(target_name, {})
    more_no_reply = (
        SELF_NAME
        if read_no_reply_as_responder.get(SELF_NAME, 0) >= read_no_reply_as_responder.get(target_name, 0)
        else target_name
    )
    no_reply_full_text = (
        f"{SELF_NAME} {read_no_reply_as_responder.get(SELF_NAME, 0)} 次（{no_reply_rates.get(SELF_NAME, 0)}%），"
        f"{target_name} {read_no_reply_as_responder.get(target_name, 0)} 次（{no_reply_rates.get(target_name, 0)}%）"
    )
    behavior_keywords = [
        winner_pair(
            "主动发起更多",
            SELF_NAME,
            initiators.get(SELF_NAME, 0),
            target_name,
            initiators.get(target_name, 0),
            "长间隔后主动发起话题次数。",
        ),
        winner_pair(
            "更常晚回",
            SELF_NAME,
            read_no_reply_as_responder.get(SELF_NAME, 0),
            target_name,
            read_no_reply_as_responder.get(target_name, 0),
            "按需回应话题未承接估算。",
        ),
        winner_pair(
            "提问更多",
            SELF_NAME,
            self_style.get("questions", 0),
            target_name,
            target_style.get("questions", 0),
            "问号和确认类表达更多。",
        ),
        winner_pair(
            "消息更长",
            SELF_NAME,
            self_style.get("avg_text_len", 0),
            target_name,
            target_style.get("avg_text_len", 0),
            "平均每条文字更长。",
        ),
        winner_pair(
            "语音更多",
            SELF_NAME,
            self_style.get("voice_ratio", 0),
            target_name,
            target_style.get("voice_ratio", 0),
            "语音消息占比更高。",
        ),
        winner_pair(
            "表情/感叹更多",
            SELF_NAME,
            self_style.get("emoji_like", 0) + self_style.get("exclamations", 0),
            target_name,
            target_style.get("emoji_like", 0) + target_style.get("exclamations", 0),
            "表情、感叹号等外显符号更多。",
        ),
    ]
    faster_responder = (
        SELF_NAME
        if (med.get(SELF_NAME) or 10**12) <= (med.get(target_name) or 10**12)
        else target_name
    )
    more_unanswered_prompt_responder = (
        SELF_NAME
        if prompt_miss_as_responder.get(SELF_NAME, 0) >= prompt_miss_as_responder.get(target_name, 0)
        else target_name
    )
    more_questioner = (
        SELF_NAME
        if self_style.get("questions", 0) >= target_style.get("questions", 0)
        else target_name
    )
    more_warmth = (
        SELF_NAME
        if self_style.get("emoji_like", 0) + self_style.get("exclamations", 0)
        >= target_style.get("emoji_like", 0) + target_style.get("exclamations", 0)
        else target_name
    )
    more_initiator = (
        SELF_NAME
        if initiators.get(SELF_NAME, 0) >= initiators.get(target_name, 0)
        else target_name
    )
    behavior_lenses = [
        {
            "title": "未见及时回复",
            "headline": f"未见及时回复：{no_reply_full_text}",
            "detail": "按明确提问、请求、确认后30分钟内没有承接或没有后续估算。",
            "evidence": f"需回应话题：{SELF_NAME} {responder_totals.get(SELF_NAME, 0)} 段，{target_name} {responder_totals.get(target_name, 0)} 段。",
        },
        {
            "title": "回应速度",
            "headline": f"{faster_responder} 的通常回复更快",
            "detail": "这里看每个人作为回应方时的中位回复时间。",
            "evidence": f"{SELF_NAME} {format_duration(med.get(SELF_NAME))}，{target_name} {format_duration(med.get(target_name))}。",
        },
        {
            "title": "提问",
            "headline": f"{more_questioner} 提问更多",
            "detail": "统计问号、确认、请求类表达。",
            "evidence": f"{SELF_NAME} {self_style.get('questions', 0)}，{target_name} {target_style.get('questions', 0)}。",
        },
        {
            "title": "表达方式",
            "headline": f"{more_warmth} 表情/感叹更多，{more_initiator} 主动发起更多",
            "detail": "只看可计数的表达特征。",
            "evidence": f"表情/感叹：{SELF_NAME} {self_style.get('emoji_like', 0) + self_style.get('exclamations', 0)}，{target_name} {target_style.get('emoji_like', 0) + target_style.get('exclamations', 0)}；主动发起：{SELF_NAME} {initiators.get(SELF_NAME, 0)}，{target_name} {initiators.get(target_name, 0)}。",
        },
    ]
    relationship = [
        {
            "title": "未见及时回复",
            "value": no_reply_full_text,
            "detail": "直接看次数和占比。",
        },
        {
            "title": "互动平衡",
            "value": f"{SELF_NAME} {pct(self_count, total)}% / {target_name} {pct(target_count, total)}%",
            "detail": "看谁承担更多表达量，避免只用总数判断投入。",
        },
        {
            "title": "谁更常开话题",
            "value": f"{initiators.get(SELF_NAME, 0)} / {initiators.get(target_name, 0)}",
            "detail": "长间隔后谁更常重新打开话题。",
        },
        {
            "title": "未见及时回复次数",
            "value": f"{sum(read_no_reply_as_responder.values())} 段",
            "detail": f"{SELF_NAME} {read_no_reply_as_responder.get(SELF_NAME, 0)} 段，{target_name} {read_no_reply_as_responder.get(target_name, 0)} 段；已排除明确结束话题的轮次。",
        },
        {
            "title": "超过 30 分钟未回复（不含夜间 0:00-7:00）",
            "value": f"{over30_total} 段",
            "detail": f"不含夜间 0:00-7:00。{SELF_NAME} {long_wait_as_responder.get(SELF_NAME, 0)} 段，{target_name} {long_wait_as_responder.get(target_name, 0)} 段。",
        },
        {
            "title": "媒介亲密度",
            "value": f"{voice.get('message_count', 0)} 条语音",
            "detail": f"语音总时长 {format_duration(voice.get('duration_total_sec'))}，结合深夜/高频期看互动强度。",
        },
    ]
    relationship.insert(
        5,
        {
            "title": "话题自然结束",
            "value": f"{closed_total} 段",
            "detail": "剔除双方均未继续发言、自然收尾的对话。",
        },
    )
    style_analogies = [
        communication_analogy(SELF_NAME, target_name, metrics, no_reply_rates),
        communication_analogy(target_name, SELF_NAME, metrics, no_reply_rates),
    ]
    return {
        "profiles": profiles,
        "relationship": relationship,
        "behavior_keywords": behavior_keywords,
        "behavior_lenses": behavior_lenses,
        "style_analogies": style_analogies,
        "suspected_no_reply_as_responder": read_no_reply_as_responder,
        "long_wait_as_responder": long_wait_as_responder,
        "needs_response_as_responder": responder_totals,
        "prompt_miss_as_responder": prompt_miss_as_responder,
    }

def script_json(value):
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def build_html(out_dir, metrics, resp):
    target_name = metrics["nickname"]
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    first_date = (metrics.get("first_time") or "")[:10]
    last_date = (metrics.get("last_time") or "")[:10]
    daily_json = script_json(metrics.get("daily", {}))
    daily_type_json = script_json(metrics.get("daily_type", {}))
    people_json = script_json([SELF_NAME, target_name])

    def heat_class(value):
        if value <= 50:
            return "heat-low"
        if value <= 200:
            return "heat-mid"
        if value <= 500:
            return "heat-high"
        return "heat-max"

    heat_legend = (
        '<div class="heat-legend"><b>颜色越深，消息条数越多</b>'
        '<span><i class="heat-dot heat-low"></i>0-50 条</span>'
        '<span><i class="heat-dot heat-mid"></i>51-200 条</span>'
        '<span><i class="heat-dot heat-high"></i>201-500 条</span>'
        '<span><i class="heat-dot heat-max"></i>500 条以上</span></div>'
    )
    heat = ['<div class="heat">']
    for who in [SELF_NAME, target_name]:
        heat.append(f'<div class="heat-label">{html.escape(who)}</div>')
        for h in range(24):
            v = int(metrics["hourly"].get(who, {}).get(str(h), 0) or metrics["hourly"].get(who, {}).get(h, 0) or 0)
            heat.append(f'<div class="heat-cell {heat_class(v)}" title="{html.escape(who)} {h}:00 {v}条">{v if v else ""}</div>')
    heat.append("</div>")

    style_rows = [
        {
            "对象": who,
            "消息": s["messages"],
            "语音占比": f'{s["voice_ratio"]}%',
            "图片占比": f'{s.get("image_ratio", 0)}%',
            "视频占比": f'{s.get("video_ratio", 0)}%',
            "文件占比": f'{s.get("file_ratio", 0)}%',
            "表情包占比": f'{s.get("sticker_ratio", 0)}%',
            "平均字数": s["avg_text_len"],
            "长消息": s["long_texts"],
            "问号": s["questions"],
            "感叹号": s["exclamations"],
            "凌晨消息": s["late_night_messages"],
        }
        for who, s in metrics["style"].items()
    ]
    timeout = metrics["response"]["timeout_over_reply_window"]
    prompt_miss = metrics["response"].get("prompt_unanswered_by_sender", {})
    needs_response = metrics["response"].get("needs_response_by_sender", {})
    med = metrics["response"]["median_response_sec_by_responder"]
    voice = metrics["voice"]
    windows = metrics["response"].get("reply_windows", {})
    reply_minutes_label = compact_number(windows.get("reply_minutes", 30))
    long_wait_as_responder = {
        SELF_NAME: timeout.get(target_name, 0),
        target_name: timeout.get(SELF_NAME, 0),
    }
    suspected_no_reply_as_responder = {
        SELF_NAME: prompt_miss.get(target_name, 0),
        target_name: prompt_miss.get(SELF_NAME, 0),
    }
    needs_response_as_responder = {
        SELF_NAME: needs_response.get(target_name, 0),
        target_name: needs_response.get(SELF_NAME, 0),
    }
    read_no_reply_rates = {
        person: pct(suspected_no_reply_as_responder.get(person, 0), needs_response_as_responder.get(person, 0))
        for person in [SELF_NAME, target_name]
    }
    no_reply_full_text = (
        f"{SELF_NAME} {suspected_no_reply_as_responder.get(SELF_NAME, 0)} 次（{read_no_reply_rates.get(SELF_NAME, 0)}%），"
        f"{target_name} {suspected_no_reply_as_responder.get(target_name, 0)} 次（{read_no_reply_rates.get(target_name, 0)}%）"
    )
    more_no_reply = (
        SELF_NAME
        if suspected_no_reply_as_responder.get(SELF_NAME, 0) >= suspected_no_reply_as_responder.get(target_name, 0)
        else target_name
    )
    cards = [
        ("总消息", metrics["message_count"]),
        ("未见及时回复", no_reply_full_text),
        ("更常晚回", more_no_reply),
        ("语音消息", f'{voice["message_count"]}'),
        ("附有转写", f'{voice["transcribed"]}/{voice["message_count"]}'),
        ("有效语音文本", f'{voice.get("text_nonempty", voice["transcribed"])}'),
    ]
    def metric_card(label, value):
        value_text = str(value)
        value_class = "metric-val long" if len(value_text) >= 18 else "metric-val"
        return f'<div class="metric"><div class="metric-label">{html.escape(label)}</div><div class="{value_class}">{html.escape(value_text)}</div></div>'

    card_html = "".join(metric_card(k, v) for k, v in cards)
    self_kw = "、".join(f"{k}({v})" for k, v in metrics["keywords"].get(SELF_NAME, [])[:18])
    target_kw = "、".join(f"{k}({v})" for k, v in metrics["keywords"].get(target_name, [])[:18])

    dashboard = metrics.get("behavior_dashboard", {})
    profile_html = "".join(
        profile_card(person, dashboard.get("profiles", {}).get(person, {"dimensions": [], "kpis": [], "tags": []}), color)
        for person, color in [(SELF_NAME, "#2563eb"), (target_name, "#e11d48")]
    )
    relationship_html = "".join(
        relationship_card(item["title"], item["value"], item["detail"])
        for item in dashboard.get("relationship", [])
    )
    keyword_html = "".join(
        behavior_keyword_card(item["label"], item["winner"], item["stat"], item["detail"])
        for item in dashboard.get("behavior_keywords", [])
    )
    lens_html = "".join(
        behavior_lens_card(item["title"], item["headline"], item["detail"], item["evidence"])
        for item in dashboard.get("behavior_lenses", [])
    )
    analogy_html = "".join(
        behavior_lens_card(item["title"], item["headline"], item["detail"], item["evidence"])
        for item in dashboard.get("style_analogies", [])
    )
    hour_totals = []
    for h in range(24):
        total_at_hour = sum(
            int(metrics["hourly"].get(who, {}).get(str(h), 0) or metrics["hourly"].get(who, {}).get(h, 0) or 0)
            for who in [SELF_NAME, target_name]
        )
        hour_totals.append((h, total_at_hour))
    peak_hour, peak_hour_count = max(hour_totals, key=lambda item: item[1]) if hour_totals else (0, 0)
    fastest_responder = min(
        [person for person in [SELF_NAME, target_name] if med.get(person) not in ("", None)],
        key=lambda person: med.get(person),
        default="",
    )
    initiators = metrics.get("initiators_after_6h_gap", {})
    most_initiator = max([SELF_NAME, target_name], key=lambda person: initiators.get(person, 0))
    highlight_items = [
        ("最高发言时段", f"{peak_hour:02d}:00", f"{peak_hour_count} 条消息"),
        ("最快回复速度", fastest_responder or "暂无", format_duration(med.get(fastest_responder)) if fastest_responder else "暂无"),
        ("最多主动发起方", most_initiator, f"{initiators.get(most_initiator, 0)} 次"),
    ]
    highlight_html = "".join(
        f'<div class="highlight-card"><span>{html.escape(label)}</span><b>{html.escape(value)}</b><em>{html.escape(detail)}</em></div>'
        for label, value, detail in highlight_items
    )
    pie_html = f"""
<section>
  <h2>全量占比与日期筛选</h2>
  <div class="filter-row">
    <label>开始 <input id="dateStart" type="date" min="{html.escape(first_date)}" max="{html.escape(last_date)}" value="{html.escape(first_date)}"></label>
    <label>结束 <input id="dateEnd" type="date" min="{html.escape(first_date)}" max="{html.escape(last_date)}" value="{html.escape(last_date)}"></label>
    <button type="button" id="resetDates">全量</button>
    <span id="rangeSummary" class="range-summary"></span>
  </div>
  <div class="pie-grid">
    <div class="pie-card">
      <h3>双方发言占比</h3>
      <div class="pie-wrap"><div id="senderPie" class="pie" aria-label="双方发言占比"></div><div id="senderLegend" class="legend"></div></div>
    </div>
    <div class="pie-card">
      <h3>消息类型占比</h3>
      <div class="pie-wrap"><div id="typePie" class="pie" aria-label="消息类型占比"></div><div id="typeLegend" class="legend"></div></div>
    </div>
  </div>
  <p class="note">默认展示全量聊天记录；改日期后两个饼图同步刷新。</p>
</section>
"""
    pie_script = """
<script>
const DAILY = __DAILY__;
const DAILY_TYPE = __DAILY_TYPE__;
const PEOPLE = __PEOPLE__;
const SENDER_COLORS = ["#2563eb", "#e11d48", "#64748b"];
const TYPE_COLORS = ["#0f766e", "#7c3aed", "#f59e0b", "#0891b2", "#84cc16", "#ef4444", "#64748b", "#a855f7", "#14b8a6", "#f97316"];
const TYPE_ORDER = ["文本", "语音", "图片", "表情", "视频", "链接/文件", "位置", "通话", "名片", "系统"];

function inRange(day, start, end) {
  return (!start || day >= start) && (!end || day <= end);
}

function collectByDate(source, start, end) {
  const out = {};
  Object.entries(source).forEach(([day, bucket]) => {
    if (!inRange(day, start, end)) return;
    Object.entries(bucket).forEach(([key, value]) => {
      out[key] = (out[key] || 0) + Number(value || 0);
    });
  });
  return out;
}

function orderedEntries(data, preferredOrder) {
  const entries = Object.entries(data).filter(([, value]) => Number(value) > 0);
  if (!preferredOrder || !preferredOrder.length) {
    return entries.sort((a, b) => Number(b[1]) - Number(a[1]));
  }
  const rank = new Map(preferredOrder.map((key, index) => [key, index]));
  return entries.sort((a, b) => {
    const ar = rank.has(a[0]) ? rank.get(a[0]) : 999;
    const br = rank.has(b[0]) ? rank.get(b[0]) : 999;
    if (ar !== br) return ar - br;
    return Number(b[1]) - Number(a[1]);
  });
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[ch]));
}

function renderPie(pieId, legendId, entries, colors) {
  const pie = document.getElementById(pieId);
  const legend = document.getElementById(legendId);
  const total = entries.reduce((sum, [, value]) => sum + Number(value || 0), 0);
  if (!total) {
    pie.style.background = "#e5e7eb";
    pie.innerHTML = "";
    legend.innerHTML = '<div class="legend-empty">当前日期范围没有消息</div>';
    return;
  }
  let acc = 0;
  const stops = [];
  const legendRows = [];
  const pieLabels = [];
  entries.forEach(([label, value], index) => {
    const color = colors[index % colors.length];
    const start = acc;
    const share = Number(value) / total * 100;
    acc += share;
    stops.push(`${color} ${start.toFixed(3)}% ${acc.toFixed(3)}%`);
    if (share >= 3) {
      const angle = (start + share / 2) * 3.6 - 90;
      const radians = angle * Math.PI / 180;
      const radius = share >= 10 ? 30 : 38;
      const x = 50 + Math.cos(radians) * radius;
      const y = 50 + Math.sin(radians) * radius;
      pieLabels.push(
        `<span class="pie-label" style="left:${x.toFixed(1)}%;top:${y.toFixed(1)}%">${escapeHtml(label)} ${share.toFixed(1)}%</span>`
      );
    }
    legendRows.push(
      `<div class="legend-row"><span class="swatch" style="background:${color}"></span><b>${escapeHtml(label)}</b><span>${Number(value).toLocaleString()} 条</span><em>${share.toFixed(1)}%</em></div>`
    );
  });
  pie.style.background = `conic-gradient(${stops.join(", ")})`;
  pie.innerHTML = pieLabels.join("");
  pie.setAttribute("aria-label", entries.map(([label, value]) => `${label} ${value}条`).join("；"));
  legend.innerHTML = legendRows.join("");
}

function refreshPies() {
  const start = document.getElementById("dateStart").value;
  const end = document.getElementById("dateEnd").value;
  const senderData = collectByDate(DAILY, start, end);
  const typeData = collectByDate(DAILY_TYPE, start, end);
  const senderEntries = orderedEntries(senderData, PEOPLE);
  const typeEntries = orderedEntries(typeData, TYPE_ORDER);
  const total = senderEntries.reduce((sum, [, value]) => sum + Number(value || 0), 0);
  renderPie("senderPie", "senderLegend", senderEntries, SENDER_COLORS);
  renderPie("typePie", "typeLegend", typeEntries, TYPE_COLORS);
  document.getElementById("rangeSummary").textContent = `${start || "最早"} 至 ${end || "最新"}，共 ${total.toLocaleString()} 条`;
}

document.getElementById("dateStart").addEventListener("change", refreshPies);
document.getElementById("dateEnd").addEventListener("change", refreshPies);
document.getElementById("resetDates").addEventListener("click", () => {
  document.getElementById("dateStart").value = document.getElementById("dateStart").min;
  document.getElementById("dateEnd").value = document.getElementById("dateEnd").max;
  refreshPies();
});
refreshPies();
</script>
""".replace("__DAILY__", daily_json).replace("__DAILY_TYPE__", daily_type_json).replace("__PEOPLE__", people_json)
    lead_html = f"""
<section class="lead">
  <h2>行为画像总览</h2>
  <div class="lead-grid">
    <div><b>未见及时回复</b><span>{no_reply_full_text}</span></div>
    <div><b>谁更常晚回</b><span>{more_no_reply}</span></div>
    <div><b>双方发言</b><span>{SELF_NAME} {metrics["by_sender"].get(SELF_NAME, 0)} / {target_name} {metrics["by_sender"].get(target_name, 0)}</span></div>
  </div>
  <p class="note">统计提问、请求或确认后超过 {reply_minutes_label} 分钟才看到回复的情况，排除夜间 0:00–7:00 和自然收尾。消息记录只提供发送时间。</p>
</section>
<section class="highlight-section"><h2>关键数据</h2><div class="highlight-grid">{highlight_html}</div></section>
{pie_html}
<section><h2>行为对比</h2><div class="keyword-grid">{keyword_html}</div></section>
<section><h2>互动结论</h2><div class="lens-grid">{lens_html}</div></section>
<section><h2>沟通气质类比</h2><div class="lens-grid">{analogy_html}</div></section>
<section><h2>两人沟通画像</h2><div class="profile-grid">{profile_html}</div></section>
<section><h2>关系动态面板</h2><div class="rel-grid">{relationship_html}</div></section>
"""
    data_files_html = """
<section><h2>输出文件</h2><table><tbody><tr><td>消息表</td><td>messages_enriched.csv</td></tr><tr><td>全量轮次回应</td><td>response_events.csv</td></tr><tr><td>超过 30 分钟未回复明细（有记录时）</td><td>unanswered_over30m.csv</td></tr><tr><td>提问或请求未见及时回复（有记录时）</td><td>unanswered_prompts.csv</td></tr><tr><td>严重滞后明细（有记录时）</td><td>unanswered_over24h.csv</td></tr><tr><td>对话统计说明</td><td>conversation_analysis.md / conversation_analysis.json</td></tr><tr><td>语音转写（输入附带时）</td><td>voice_transcripts.csv / voice_transcripts.json</td></tr><tr><td>统计指标</td><td>metrics.json</td></tr></tbody></table></section>
"""
    disclaimer_html = """
<section><h2>免责声明</h2><p class="note">本报告只基于本地聊天记录做行为统计和风格参考，不做心理诊断。MBTI、Big Five、星座元素等描述只是从对话行为反推的类比，不代表真实人格、出生星座或专业评估。</p></section>
"""

    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(target_name)} 微信聊天分析</title>
<style>
body{{margin:0;font-family:"Microsoft YaHei",Arial,sans-serif;color:#172033;background:#f7f8fb}}header{{padding:28px 36px 18px;background:#fff;border-bottom:1px solid #e5e7eb}}h1{{margin:0 0 8px;font-size:28px}}h2{{margin:0 0 14px;font-size:20px}}h3{{margin:0 0 12px;font-size:18px}}.sub{{color:#64748b}}.version{{display:inline-block;margin-top:9px;padding:5px 10px;border-radius:6px;background:#fff1f2;color:#be123c;font-weight:700;font-size:12px}}main{{max-width:1120px;margin:0 auto;padding:24px 28px 48px}}.grid{{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin-bottom:18px}}.metric{{background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:14px}}.metric-label{{color:#64748b;font-size:12px}}.metric-val{{font-size:24px;font-weight:700;margin-top:6px}}section{{background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:18px 20px;margin:18px 0}}.lead{{border-left:5px solid #e11d48}}.lead-grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}.lead-grid div{{background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;padding:12px}}.lead-grid b{{display:block;font-size:13px;color:#64748b;margin-bottom:7px}}.lead-grid span{{font-size:18px;font-weight:700}}.profile-grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.profile-card{{border:1px solid #e5e7eb;border-radius:8px;padding:16px;background:#fcfdff}}.mini-grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:10px}}.mini{{background:#f8fafc;border-radius:7px;padding:8px}}.mini span{{display:block;color:#64748b;font-size:11px}}.mini b{{font-size:16px}}.tags{{margin:8px 0 12px}}.tag{{display:inline-block;background:#eef2ff;color:#3730a3;border-radius:999px;padding:4px 9px;margin:0 6px 6px 0;font-size:12px}}.score-row{{margin:11px 0}}.score-top{{display:flex;justify-content:space-between;font-size:13px;margin-bottom:5px}}.score-track{{height:8px;background:#e5e7eb;border-radius:999px;overflow:hidden}}.score-fill{{height:100%;border-radius:999px}}.score-detail{{color:#64748b;font-size:12px;margin-top:4px}}.keyword-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}.keyword-card{{border:1px solid #dbeafe;background:#f8fbff;border-radius:8px;padding:14px}}.keyword-label{{color:#2563eb;font-size:12px;font-weight:700;margin-bottom:8px}}.keyword-winner{{font-size:24px;font-weight:800;margin-bottom:4px}}.keyword-stat{{color:#172033;font-weight:700;margin-bottom:8px}}.keyword-detail{{color:#64748b;font-size:12px;line-height:1.5}}.lens-grid{{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}}.lens-card{{border:1px solid #c7d2fe;background:#fbfdff;border-radius:8px;padding:14px}}.lens-title{{color:#4338ca;font-size:12px;font-weight:700;margin-bottom:8px}}.lens-headline{{font-size:18px;font-weight:800;margin-bottom:8px}}.lens-detail{{color:#475569;font-size:13px;line-height:1.6;margin-bottom:8px}}.lens-evidence{{color:#64748b;background:#f8fafc;border-radius:6px;padding:8px;font-size:12px;line-height:1.5}}.rel-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}}.rel-card{{background:#fff7ed;border:1px solid #fed7aa;border-radius:8px;padding:12px}}.rel-title{{color:#9a3412;font-size:12px}}.rel-value{{font-size:20px;font-weight:700;margin:6px 0}}.rel-detail{{color:#7c2d12;font-size:12px;line-height:1.5}}.filter-row{{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center;margin-bottom:16px}}.filter-row label{{display:flex;gap:6px;align-items:center;color:#475569;font-size:13px}}.filter-row input{{height:32px;border:1px solid #cbd5e1;border-radius:6px;padding:0 8px;font-family:inherit}}.filter-row button{{height:32px;border:1px solid #e11d48;background:#e11d48;color:#fff;border-radius:6px;padding:0 14px;font-family:inherit;cursor:pointer}}.range-summary{{color:#64748b;font-size:13px}}.pie-grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.pie-card{{border:1px solid #e5e7eb;border-radius:8px;padding:16px;background:#fcfdff}}.pie-wrap{{display:grid;grid-template-columns:180px 1fr;gap:18px;align-items:center}}.pie{{width:180px;aspect-ratio:1;border-radius:50%;background:#e5e7eb;box-shadow:inset 0 0 0 1px rgba(15,23,42,.08)}}.legend{{display:grid;gap:8px}}.legend-row{{display:grid;grid-template-columns:14px minmax(70px,1fr) auto 52px;gap:8px;align-items:center;font-size:13px}}.legend-row span,.legend-row em{{color:#64748b;font-style:normal;text-align:right}}.legend-row b{{font-weight:600}}.swatch{{width:12px;height:12px;border-radius:3px}}.legend-empty{{color:#64748b;font-size:13px}}.chart-svg{{width:100%;height:auto}}.axis{{fill:#64748b;font-size:12px}}table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{border-bottom:1px solid #edf0f4;padding:8px 9px;text-align:left;vertical-align:top}}th{{color:#475569;background:#f8fafc}}.heat{{display:grid;grid-template-columns:90px repeat(24,1fr);gap:3px;align-items:center}}.heat-label{{color:#475569;font-size:13px}}.heat-cell{{height:28px;border-radius:4px;color:#fff;font-size:11px;display:flex;align-items:center;justify-content:center}}.note{{color:#64748b;font-size:13px;line-height:1.7}}.kw{{line-height:1.8}}@media(max-width:900px){{.grid,.profile-grid,.lead-grid,.rel-grid,.pie-grid,.keyword-grid,.lens-grid{{grid-template-columns:1fr}}.pie-wrap{{grid-template-columns:1fr;justify-items:center}}main{{padding:16px}}}}
.grid,.lead-grid{{grid-template-columns:repeat(3,1fr)}}.metric-val.long{{font-size:20px;line-height:1.35}}.highlight-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}.highlight-card{{background:#fff7ed;border-radius:8px;padding:14px}}.highlight-card span{{display:block;color:#9a3412;font-size:12px;font-weight:700}}.highlight-card b{{display:block;font-size:24px;margin:6px 0;color:#172033}}.highlight-card em{{display:block;color:#7c2d12;font-size:13px;font-style:normal}}.pie{{position:relative;overflow:hidden;box-shadow:none}}.pie-label{{position:absolute;transform:translate(-50%,-50%);max-width:72px;padding:2px 4px;border-radius:4px;background:rgba(15,23,42,.42);color:#fff;font-size:11px;font-weight:700;line-height:1.2;text-align:center;text-shadow:0 1px 2px rgba(0,0,0,.35);pointer-events:none}}.heat-legend{{display:flex;gap:12px;align-items:center;margin-bottom:10px;color:#475569;font-size:12px}}.heat-legend b{{color:#172033;font-size:13px}}.heat-legend span{{display:flex;gap:5px;align-items:center}}.heat-dot{{display:inline-block;width:12px;height:12px;border-radius:3px}}.heat-low{{background:#e5e7eb;color:#64748b}}.heat-mid{{background:#93c5fd;color:#0f172a}}.heat-high{{background:#1d4ed8;color:#fff}}.heat-max{{background:#be123c;color:#fff}}section,.metric,.lead-grid div,.profile-card,.pie-card,.keyword-card,.lens-card,.rel-card{{box-shadow:none}}section{{border-color:#edf0f4}}.metric,.lead-grid div,.profile-card,.pie-card,.keyword-card,.lens-card{{border-color:#edf0f4}}
</style></head><body>
<header><h1>{html.escape(target_name)} / {html.escape(metrics["chat"])} 微信聊天分析</h1><div class="sub">{html.escape(metrics["first_time"])} 至 {html.escape(metrics["last_time"])}</div><div class="version">生成时间 {html.escape(generated_at)}</div></header>
<main>
<div class="grid">{card_html}</div>
{lead_html}
<section><h2>24小时分布</h2>{heat_legend}{''.join(heat)}</section>
<section><h2>沟通风格</h2>{html_table(style_rows, ["对象", "消息", "语音占比", "图片占比", "视频占比", "文件占比", "表情包占比", "平均字数", "长消息", "问号", "感叹号", "凌晨消息"])}<p class="note">{voice["message_count"]} 条语音中，{voice["transcribed"]} 条附有转写文本。</p></section>
<section><h2>高频词</h2><div class="kw"><b>{SELF_NAME}：</b>{html.escape(self_kw)}</div><div class="kw"><b>{html.escape(target_name)}：</b>{html.escape(target_kw)}</div></section>
{data_files_html}
{disclaimer_html}
</main></body></html>"""
    doc = doc.replace("</body></html>", pie_script + "\n</body></html>")
    mobile_css = "@media(max-width:900px){.grid,.profile-grid,.lead-grid,.rel-grid,.pie-grid,.keyword-grid,.lens-grid{grid-template-columns:1fr}.pie-wrap{grid-template-columns:1fr;justify-items:center}main{padding:16px}}"
    doc = doc.replace(mobile_css, "")
    out = out_dir / "visual_report.html"
    out.write_text(doc, encoding="utf-8")
    return out
