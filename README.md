# 微信聊天分析器

在本机统计双人聊天的消息数量、活跃天数、消息类型和回复间隔，生成 HTML 报告、JSON 和 CSV。回复间隔来自消息时间，报告中的回复推测不代表对方已读。

## 跑通虚构样例

安装 Python 3.10 或更新版本，在仓库根目录运行：

```sh
python main.py examples/chat.json --self-name 示例甲 --peer 示例乙 --output output
```

打开 `output/visual_report.html`。样例有 5 条消息、2 位参与者，以及 1 条带示例转写文本的语音消息。

## 输入格式

提供你有权处理的聊天导出 JSON。可以直接用消息数组，也可以用含 `messages` 数组的对象。每条消息包含 `sender`、Unix 秒级 `timestamp`，可选 `type`、`content` 和 `local_id`。语音如有已生成的文字，可填入 `transcript`。参考 [虚构聊天](examples/chat.json)。

分析过程只读取指定文件。报告及 CSV 可能包含对话片段，请保存在本地私有目录。
