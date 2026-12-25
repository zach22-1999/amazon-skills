#!/usr/bin/env python3
"""将草稿 HTML 与本包自带的 rk-ui.css / rk-ui.js 及 JSON 数据打包为离线单文件 HTML。

用法：
  python3 scripts/pack_html.py draft.html --data out/focus_summary.json --output SQP分析报告.html
"""
import argparse
import json
import re
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"
PLACEHOLDERS = ("【待", "TODO", "TBD", "lorem", "{{", "}}")


def bundle(html: str, data=None) -> str:
    css = (ASSETS / "rk-ui.css").read_text(encoding="utf-8")
    js = (ASSETS / "rk-ui.js").read_text(encoding="utf-8")
    link = re.compile(r'<link[^>]+href="[^"]*rk-ui\.css"[^>]*>')
    script = re.compile(r'<script[^>]+src="[^"]*rk-ui\.js"[^>]*>\s*</script>')
    if len(link.findall(html)) != 1 or len(script.findall(html)) != 1:
        raise ValueError("需要且只需要各一处 rk-ui.css 与 rk-ui.js 引用")
    if data is not None:
        slot = re.compile(r'(<script type="application/json" id="rk-data">)(.*?)(</script>)', re.S)
        if len(slot.findall(html)) != 1:
            raise ValueError('给了 --data，但页面里没有唯一的 <script type="application/json" id="rk-data"></script>')
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
        html = slot.sub(lambda m: m.group(1) + payload + m.group(3), html)
    # 数据先嵌、组件后内联：避免组件源码注释里的示例标签干扰数据位匹配
    html = link.sub(lambda _: "<style>\n" + css + "\n</style>", html)
    html = script.sub(lambda _: "<script>\n" + js + "\n</script>", html)
    return html


def problems(html: str) -> list[str]:
    found = []
    for m in re.finditer(r'<(?:script|link|img)[^>]+(?:src|href)="(https?:)?//[^"]+"', html):
        found.append("外链资源：" + m.group(0)[:80])
    body = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    for p in PLACEHOLDERS:
        if p in body:
            found.append("残留占位符：" + p)
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", help="模型撰写的 HTML 草稿")
    ap.add_argument("--data", help="嵌入 rk-data 数据位的 JSON 文件（如 focus_summary.json）")
    ap.add_argument("--output", required=True, help="输出的单文件 HTML 路径")
    a = ap.parse_args()
    out = Path(a.output)
    if out.exists():
        sys.exit("输出文件已存在，避免覆盖")
    data = json.loads(Path(a.data).read_text(encoding="utf-8")) if a.data else None
    try:
        html = bundle(Path(a.source).read_text(encoding="utf-8"), data)
    except ValueError as exc:
        sys.exit(str(exc))
    issues = problems(html)
    if issues:
        sys.exit("未打包：\n" + "\n".join(issues))
    out.write_text(html, encoding="utf-8")
    print(json.dumps({"output": str(out), "bytes": out.stat().st_size}, ensure_ascii=False))


if __name__ == "__main__":
    main()
