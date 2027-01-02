"""
AI 电脑管家 · 程序与功能使用追踪管理器 (Program & Feature Usage Manager)

通用设计，不硬编码任何个人路径：
- 从本机 apps_registry.json（已加入 .gitignore）读取用户注册的本地程序列表；
- 接收前端页面 usage_tracker.js 上报的按钮/功能发现与点击事件，写入本机 usage_stats.json；
- 按「最久未使用 / 从未点击」排序，识别长期闲置的程序和功能按钮，提示用户可评估删减。
"""

import datetime
import json
import os
import socket
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REGISTRY_FILE = os.path.join(BASE_DIR, "apps_registry.json")
STATS_FILE = os.path.join(BASE_DIR, "usage_stats.json")

_lock = threading.Lock()
DETACHED = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _days_since(ts_str: Optional[str]) -> Optional[int]:
    if not ts_str:
        return None
    try:
        dt = datetime.datetime.strptime(ts_str[:10], "%Y-%m-%d")
        return max(0, (datetime.datetime.now() - dt).days)
    except ValueError:
        return None


def _port_alive(port: Optional[int]) -> Optional[bool]:
    if not port:
        return None
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.6):
            return True
    except OSError:
        return False


def load_registry() -> List[Dict[str, Any]]:
    try:
        with open(REGISTRY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        apps = data.get("apps", [])
        return apps if isinstance(apps, list) else []
    except (OSError, ValueError):
        return []


def load_stats() -> Dict[str, Any]:
    with _lock:
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {"apps": {}}
        except (OSError, ValueError):
            return {"apps": {}}


def _save_stats_unlocked(data: Dict[str, Any]) -> None:
    tmp = STATS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATS_FILE)


def record_telemetry(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    接收来自本地网页/程序的埋点事件：
    - event == "discover": {"app": "dashboard", "features": [{"id": "...", "label": "..."}]}
    - event == "click":    {"app": "dashboard", "feature_id": "...", "label": "..."}
    - event == "batch":    {"events": [ ... ]}
    """
    events = payload.get("events") if payload.get("event") == "batch" else [payload]
    if not isinstance(events, list):
        return {"ok": False, "msg": "invalid payload"}

    now = _now_str()
    processed = 0

    with _lock:
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {"apps": {}}
        except (OSError, ValueError):
            data = {"apps": {}}

        apps_map = data.setdefault("apps", {})

        for ev in events[:200]:
            if not isinstance(ev, dict):
                continue
            app_id = str(ev.get("app") or "").strip()[:64]
            if not app_id:
                continue
            app_rec = apps_map.setdefault(app_id, {
                "first_seen": now,
                "last_opened": now,
                "last_used": None,
                "open_count": 0,
                "features": {},
            })
            feats = app_rec.setdefault("features", {})
            ev_type = str(ev.get("event") or "click").lower()
            ev_ts = str(ev.get("ts") or now)[:19]

            if ev_type == "discover":
                app_rec["last_opened"] = ev_ts
                app_rec["open_count"] = int(app_rec.get("open_count", 0)) + 1
                for item in (ev.get("features") or [])[:300]:
                    if not isinstance(item, dict):
                        continue
                    fid = str(item.get("id") or "").strip()[:120]
                    lbl = str(item.get("label") or fid).strip()[:120]
                    if not fid:
                        continue
                    if fid not in feats:
                        feats[fid] = {
                            "label": lbl,
                            "clicks": 0,
                            "first_seen": ev_ts,
                            "last_used": None,
                        }
                    elif lbl:
                        feats[fid]["label"] = lbl
                processed += 1
            elif ev_type == "click":
                fid = str(ev.get("feature_id") or "").strip()[:120]
                lbl = str(ev.get("label") or fid).strip()[:120]
                if not fid:
                    continue
                frec = feats.setdefault(fid, {
                    "label": lbl,
                    "clicks": 0,
                    "first_seen": ev_ts,
                    "last_used": None,
                })
                if lbl:
                    frec["label"] = lbl
                frec["clicks"] = int(frec.get("clicks", 0)) + 1
                frec["last_used"] = ev_ts
                app_rec["last_used"] = ev_ts
                processed += 1

        _save_stats_unlocked(data)

    return {"ok": True, "processed": processed}


def get_programs_overview(stale_days: int = 30) -> Dict[str, Any]:
    """合并已注册程序清单与使用统计，按「最久未用 / 从未点击」排序输出。"""
    registry = load_registry()
    stats = load_stats().get("apps", {})

    reg_by_id = {str(a.get("id")): a for a in registry if a.get("id")}
    # 也把收到过埋点但未写入 registry 的程序展示出来
    all_ids = list(reg_by_id.keys()) + [aid for aid in stats.keys() if aid not in reg_by_id]

    programs = []
    total_stale_features = 0

    for aid in all_ids:
        meta = reg_by_id.get(aid, {"id": aid, "label": aid, "port": None, "note": "自动发现的已接入页面"})
        st = stats.get(aid, {})
        raw_feats = st.get("features", {})

        feat_list = []
        stale_cnt = 0
        for fid, f in raw_feats.items():
            clicks = int(f.get("clicks", 0))
            last_used = f.get("last_used")
            unused_days = _days_since(last_used)
            first_seen_days = _days_since(f.get("first_seen")) or 0
            is_stale = (clicks == 0 and first_seen_days >= stale_days) or (unused_days is not None and unused_days >= stale_days)
            never_used = clicks == 0
            if is_stale or never_used:
                stale_cnt += 1
            feat_list.append({
                "id": fid,
                "label": f.get("label") or fid,
                "clicks": clicks,
                "first_seen": (f.get("first_seen") or "")[:10],
                "last_used": (last_used or "")[:10] if last_used else None,
                "unused_days": unused_days,
                "never_used": never_used,
                "is_stale": is_stale,
            })

        # 功能排序：从未点击优先，其次按闲置天数从大到小，再按点击次数从少到多
        feat_list.sort(key=lambda x: (
            0 if x["never_used"] else 1,
            -(x["unused_days"] if x["unused_days"] is not None else 99999),
            x["clicks"],
            x["label"],
        ))

        total_stale_features += stale_cnt
        app_last_used = st.get("last_used") or st.get("last_opened")
        app_unused_days = _days_since(app_last_used)
        port = meta.get("port")

        programs.append({
            "id": aid,
            "label": meta.get("label") or aid,
            "port": port,
            "alive": _port_alive(port),
            "note": meta.get("note") or "",
            "can_start": bool(meta.get("cmd")),
            "open_count": int(st.get("open_count", 0)),
            "last_used": (app_last_used or "")[:10] if app_last_used else None,
            "unused_days": app_unused_days,
            "tracked": aid in stats,
            "feature_count": len(feat_list),
            "stale_feature_count": stale_cnt,
            "features": feat_list,
        })

    # 程序排序：最久未用 / 无记录排前面
    programs.sort(key=lambda p: (
        -(p["unused_days"] if p["unused_days"] is not None else 99999),
        p["open_count"],
        p["label"],
    ))

    return {
        "stale_days": stale_days,
        "program_count": len(programs),
        "total_stale_features": total_stale_features,
        "programs": programs,
    }


def start_program(app_id: str) -> Dict[str, Any]:
    """按白名单启动 apps_registry.json 中注册的本地程序。"""
    registry = load_registry()
    meta = next((a for a in registry if a.get("id") == app_id), None)
    if not meta:
        return {"ok": False, "msg": f"未在注册表中找到程序：{app_id}"}
    port = meta.get("port")
    if port and _port_alive(port):
        return {"ok": True, "msg": f"{meta.get('label', app_id)} 已在端口 {port} 运行中"}
    cmd = meta.get("cmd")
    if not cmd or not isinstance(cmd, list):
        return {"ok": False, "msg": "该程序未配置启动命令"}
    try:
        env = os.environ.copy()
        if isinstance(meta.get("env"), dict):
            env.update({str(k): str(v) for k, v in meta["env"].items()})
        subprocess.Popen(cmd, env=env, creationflags=DETACHED)
        return {"ok": True, "msg": f"已启动 {meta.get('label', app_id)}"}
    except Exception as exc:
        return {"ok": False, "msg": f"启动失败：{exc}"}


def remove_feature_record(app_id: str, feature_id: str) -> Dict[str, Any]:
    """当用户已从源码删掉某个闲置按钮后，从统计记录中移除它。"""
    with _lock:
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {"ok": False, "msg": "暂无统计数据"}
        feats = data.get("apps", {}).get(app_id, {}).get("features", {})
        if feature_id in feats:
            del feats[feature_id]
            _save_stats_unlocked(data)
            return {"ok": True, "msg": "已从追踪列表中移除该功能"}
        return {"ok": False, "msg": "未找到该功能记录"}
