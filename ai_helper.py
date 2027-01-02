"""
AI 辅助诊断模块 — 将脱敏后的扫描报告交由任意 OpenAI 兼容模型（DeepSeek / 豆包 / OpenAI / 本地 Ollama）
生成通俗易懂的“人类清理提示与风险解读”。
"""

import json
import urllib.error
import urllib.request
from typing import Any, Dict


def build_sanitized_report(scan_data: Dict[str, Any]) -> str:
    """构造完全脱敏（不含真实用户名）的结构化磁盘报告，可直接复制给任意 AI 聊天窗口。"""
    lines = ["# Windows 磁盘空间脱敏扫描报告", ""]
    lines.append("## 1. 磁盘概况")
    for d in scan_data.get("drives", []):
        lines.append(f"- {d['drive']} 总容量 {d['total_gb']} GB，已用 {d['used_gb']} GB（{d['used_pct']}%），剩余 {d['free_gb']} GB")

    lines.append("\n## 2. 🟢 安全缓存与更新残留")
    for item in scan_data.get("safe", [])[:15]:
        lines.append(f"- {item['name']} | {item['size_mb']} MB | 路径: {item['display_path']} | 最近改动: {item.get('latest') or '-'}")

    lines.append("\n## 3. 🟡 AI 工具历史数据与旧日志（按时间筛选）")
    for item in scan_data.get("aged", [])[:15]:
        lines.append(f"- {item['name']} | 可清 {item['size_mb']} MB | 路径: {item['display_path']} | 最近改动: {item.get('latest') or '-'}")

    lines.append("\n## 3.5 💾 D 盘等非系统盘项目缓存与历史快照（按最后调用时间从旧到新）")
    for item in scan_data.get("dproject", [])[:15]:
        lines.append(
            f"- {item['name']} | {item['size_mb']} MB | {item['files']} 个 | "
            f"最后调用: {item.get('latest') or '-'} | 路径: {item['display_path']}"
        )

    lines.append("\n## 3.8 ⏳ 全盘陈年旧账（超过设定天数未动，按最久未动排序）")
    for item in scan_data.get("stale", [])[:20]:
        lines.append(
            f"- {item['name']} | {item['size_mb']} MB | 已闲置 {item.get('age_days', '?')} 天 | "
            f"最后改动: {item.get('latest') or '-'} | 路径: {item['display_path']}"
        )

    lines.append("\n## 4. 🔴 大体积安装包/压缩包（桌面与下载目录）")
    for item in scan_data.get("installers", [])[:15]:
        lines.append(f"- {item['name']} | {item['size_mb']} MB | 修改日期: {item.get('latest') or '-'} | 路径: {item['display_path']}")

    lines.append("\n## 5. 本机已安装大型软件（Top 15）")
    for app in scan_data.get("apps", [])[:15]:
        lines.append(f"- {app['name']} | 约 {app['size_mb']} MB | 安装日期: {app.get('install_date') or '-'}")

    prog_ov = scan_data.get("programs_overview") or {}
    progs = prog_ov.get("programs") or []
    if progs:
        lines.append("\n## 6. 🧩 已托管本地程序与按钮/功能闲置统计（按最久未用排序）")
        for p in progs[:20]:
            st_txt = "运行中" if p.get("alive") is True else ("未启动" if p.get("alive") is False else "静态页/脚本")
            lines.append(
                f"- 程序「{p['label']}」({p['id']}) | 状态: {st_txt} | 最后使用: {p.get('last_used') or '暂无记录'} | "
                f"已追踪功能 {p.get('feature_count', 0)} 个（长期未用/0次点击 {p.get('stale_feature_count', 0)} 个）"
            )
            for f in (p.get("features") or [])[:8]:
                if f.get("never_used") or f.get("is_stale"):
                    age = "从未点击" if f.get("never_used") else f"闲置 {f.get('unused_days')} 天"
                    lines.append(f"    · [可评估删减] 按钮「{f['label']}」({age}, 累计点击 {f['clicks']} 次)")

    lines.append("\n---")
    lines.append("请你扮演一位严谨、说人话的电脑清理顾问：")
    lines.append("1. 用大白话告诉我上面哪些可以**闭眼安全删**、哪些**绝对别乱动**；")
    lines.append("2. 指出可能存在的重复软件、陈年旧账或 AI 缓存黑洞；")
    lines.append("3. 给出简洁的分步清理优先级建议（并说明每一步的风险）。")
    return "\n".join(lines)


def ask_ai_advisor(
    report_text: str,
    api_base: str,
    api_key: str,
    model: str,
) -> Dict[str, Any]:
    """调用 OpenAI 兼容接口（支持 DeepSeek、OpenAI、Ollama 等）生成清理建议。"""
    base = (api_base or "").strip().rstrip("/")
    if not base:
        return {"ok": False, "error": "请先填写 API 地址（例如 https://api.deepseek.com/v1 或 http://localhost:11434/v1）"}

    url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    payload = {
        "model": (model or "deepseek-chat").strip(),
        "messages": [
            {
                "role": "system",
                "content": "你是一位严谨、懂 Windows 与现代 AI/开发工具缓存结构的电脑清理顾问。请用简洁通俗的中文给普通用户做风险提示与清理优先级建议，重点标出哪些安全、哪些有风险、不要误删什么。",
            },
            {"role": "user", "content": report_text},
        ],
        "temperature": 0.3,
    }

    headers = {"Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
            content = body["choices"][0]["message"]["content"]
            return {"ok": True, "reply": content}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        return {"ok": False, "error": f"HTTP {e.code}: {detail}"}
    except Exception as exc:
        return {"ok": False, "error": f"请求失败：{exc}"}
