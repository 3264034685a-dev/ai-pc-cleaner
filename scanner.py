"""
AI 电脑管家 (AI PC Cleaner) — 核心扫描与安全清理模块
纯 Python 标准库实现，不硬编码任何个人路径或隐私信息。
"""

import ctypes
import ctypes.wintypes
import datetime
import os
import pathlib
import shutil
import subprocess
import sys
import winreg
from typing import Any, Dict, List, Optional


# ── Windows 原生工具（回收站、管理员检测、盘符信息） ────────────────────────────

class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.wintypes.HWND),
        ("wFunc", ctypes.wintypes.UINT),
        ("pFrom", ctypes.wintypes.LPCWSTR),
        ("pTo", ctypes.wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", ctypes.wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.wintypes.LPCWSTR),
    ]


FO_DELETE = 0x0003
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_NOERRORUI = 0x0400
FOF_SILENT = 0x0004


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def send_to_recycle_bin(path: str) -> bool:
    """使用 Windows 原生 SHFileOperationW 将文件或文件夹移入回收站。"""
    if not os.path.exists(path):
        return True
    norm = os.path.abspath(path)
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = norm + "\0\0"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return res == 0 and not op.fAnyOperationsAborted


def sanitize_path(path: str) -> str:
    """将路径中的当前用户名脱敏为 <USER>，用于生成发给 AI 的隐私安全报告。"""
    if not path:
        return ""
    home = os.path.expanduser("~")
    username = os.path.basename(home)
    sanitized = path.replace(home, r"C:\Users\<USER>")
    if username and len(username) >= 2:
        sanitized = sanitized.replace(f"\\{username}\\", "\\<USER>\\")
    return sanitized


def get_drives_info() -> List[Dict[str, Any]]:
    """枚举所有本地固定磁盘并获取容量。"""
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if bitmask & (1 << i):
            letter = chr(65 + i)
            root = f"{letter}:\\"
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(root)
            if drive_type == 3:  # DRIVE_FIXED
                try:
                    usage = shutil.disk_usage(root)
                    total_gb = round(usage.total / (1024 ** 3), 2)
                    free_gb = round(usage.free / (1024 ** 3), 2)
                    used_gb = round(usage.used / (1024 ** 3), 2)
                    pct = round((usage.used / usage.total) * 100, 1) if usage.total else 0
                    drives.append({
                        "drive": f"{letter}:",
                        "total_gb": total_gb,
                        "used_gb": used_gb,
                        "free_gb": free_gb,
                        "used_pct": pct,
                    })
                except OSError:
                    pass
    return drives


def _dir_stats(path: str, max_files: int = 80000) -> Dict[str, Any]:
    """统计目录总大小（字节）、文件数及最新/最旧修改时间戳。"""
    total_bytes = 0
    file_count = 0
    latest_ts = 0.0
    oldest_ts = float("inf")

    if not os.path.exists(path):
        return {"bytes": 0, "files": 0, "latest": None, "oldest": None}

    if os.path.isfile(path):
        try:
            st = os.stat(path)
            return {
                "bytes": st.st_size,
                "files": 1,
                "latest": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
                "oldest": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
            }
        except OSError:
            return {"bytes": 0, "files": 0, "latest": None, "oldest": None}

    stack = [path]
    while stack and file_count < max_files:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            st = entry.stat(follow_symlinks=False)
                            total_bytes += st.st_size
                            file_count += 1
                            if st.st_mtime > latest_ts:
                                latest_ts = st.st_mtime
                            if st.st_mtime < oldest_ts:
                                oldest_ts = st.st_mtime
                            if file_count >= max_files:
                                break
                    except OSError:
                        continue
        except OSError:
            continue

    return {
        "bytes": total_bytes,
        "files": file_count,
        "latest": datetime.datetime.fromtimestamp(latest_ts).strftime("%Y-%m-%d") if latest_ts > 0 else None,
        "oldest": datetime.datetime.fromtimestamp(oldest_ts).strftime("%Y-%m-%d") if oldest_ts < float("inf") else None,
    }


def _fmt_mb(size_bytes: int) -> float:
    return round(size_bytes / (1024 ** 2), 1)


# ── 模块 1：🟢 安全缓存与更新器残留 ──────────────────────────────────────────────

def scan_safe_caches() -> List[Dict[str, Any]]:
    home = os.path.expanduser("~")
    local_app = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    roaming_app = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))

    candidates = [
        ("系统用户临时目录 (Temp)", os.path.join(local_app, "Temp"), "软件运行时留下的临时文件，正在使用的会自动跳过。", True, False),
        ("Windows 更新下载缓存", r"C:\Windows\SoftwareDistribution\Download", "系统更新下载的安装包缓存，更新完成后可安全清理（需管理员权限）。", True, True),
        ("Python uv 下载缓存", os.path.join(local_app, "uv", "cache"), "uv 包管理器的本地下载缓存，删除不影响已安装环境。", False, False),
        ("Python pip 下载缓存", os.path.join(local_app, "pip", "cache"), "pip 安装依赖时留下的压缩包缓存。", False, False),
        ("Node.js npm 缓存 (Local)", os.path.join(local_app, "npm-cache"), "npm 本地包缓存，删后按需重新下载。", False, False),
        ("Node.js npm 缓存 (Roaming)", os.path.join(roaming_app, "npm-cache"), "npm 本地包缓存，删后按需重新下载。", False, False),
        ("HuggingFace 本地模型缓存", os.path.join(home, ".cache", "huggingface"), "本地 AI 工具下载过的开源模型缓存，删后若再次使用会重新下载。", False, False),
        ("ModelScope 本地模型缓存", os.path.join(home, ".cache", "modelscope"), "魔搭开源模型本地缓存，删后若再次使用会重新下载。", False, False),
        ("VS Code 缓存", os.path.join(roaming_app, "Code", "Cache"), "VS Code 界面与静态资源缓存。", True, False),
        ("VS Code CachedData", os.path.join(roaming_app, "Code", "CachedData"), "VS Code 旧版编译字节码缓存。", True, False),
        ("Edge 浏览器缓存", os.path.join(local_app, "Microsoft", "Edge", "User Data", "Default", "Cache"), "Edge 网页图片与脚本缓存，不影响书签与密码。", True, False),
        ("Chrome 浏览器缓存", os.path.join(local_app, "Google", "Chrome", "User Data", "Default", "Cache"), "Chrome 网页缓存，不影响书签与密码。", True, False),
    ]

    # 动态发现 *-updater 目录（Electron 等软件自动更新器残留安装包）
    if os.path.isdir(local_app):
        try:
            with os.scandir(local_app) as it:
                for entry in it:
                    if entry.is_dir() and entry.name.lower().endswith("-updater"):
                        candidates.append((
                            f"自动更新器残留 ({entry.name})",
                            entry.path,
                            "桌面软件自动更新后遗留的安装包缓存，安全可清。",
                            False,
                            False,
                        ))
        except OSError:
            pass

    results = []
    for name, path, desc, keep_root, needs_admin in candidates:
        if not os.path.exists(path):
            continue
        stats = _dir_stats(path)
        size_mb = _fmt_mb(stats["bytes"])
        if size_mb < 1.0:
            continue
        results.append({
            "id": f"safe::{path}",
            "category": "safe",
            "risk": "green",
            "name": name,
            "path": path,
            "display_path": sanitize_path(path),
            "size_mb": size_mb,
            "files": stats["files"],
            "latest": stats["latest"],
            "description": desc,
            "keep_root": keep_root,
            "needs_admin": needs_admin,
        })

    results.sort(key=lambda x: x["size_mb"], reverse=True)
    return results


# ── 模块 2：🟡 按最后使用时间筛选（AI 工具历史与日志缓存） ────────────────────────

def scan_aged_ai_data(older_than_days: int = 30) -> List[Dict[str, Any]]:
    home = os.path.expanduser("~")
    cutoff = datetime.datetime.now() - datetime.timedelta(days=older_than_days)
    cutoff_ts = cutoff.timestamp()

    # 通用 AI / 开发工具数据目录（全基于 HOME 动态定位）
    ai_roots = [
        ("WorkBuddy 历史数据", os.path.join(home, ".workbuddy"), ["blobs", "cache", "traces", "logs", "audit-log", "clipboard-images", "file-history"]),
        ("Codex 历史数据", os.path.join(home, ".codex"), ["logs", "cache", "sessions"]),
        ("Gemini / Antigravity 缓存", os.path.join(home, ".gemini"), ["cache", "logs"]),
        ("Ollama 本地模型", os.path.join(home, ".ollama", "models"), []),
        ("QwenWork 历史数据", os.path.join(home, ".qwenworkcn"), ["cache", "logs", "blobs"]),
    ]

    results = []

    for label, root, subdirs in ai_roots:
        if not os.path.isdir(root):
            continue

        if not subdirs:
            stats = _dir_stats(root)
            size_mb = _fmt_mb(stats["bytes"])
            if size_mb >= 10.0:
                results.append({
                    "id": f"aged_dir::{root}",
                    "category": "aged",
                    "risk": "yellow",
                    "name": f"{label}（整目录参考）",
                    "path": root,
                    "display_path": sanitize_path(root),
                    "size_mb": size_mb,
                    "files": stats["files"],
                    "latest": stats["latest"],
                    "description": "本地模型或大体积 AI 数据目录，建议确认不再使用后再删。",
                    "keep_root": True,
                    "older_than_days": 0,
                    "is_recent": True,
                })
            continue

        for sub in subdirs:
            sp = os.path.join(root, sub)
            if not os.path.isdir(sp):
                continue
            # 统计超过 older_than_days 天的旧文件体积 vs 总体积
            old_bytes = 0
            old_count = 0
            total_bytes = 0
            latest_ts = 0.0
            stack = [sp]
            while stack:
                cur = stack.pop()
                try:
                    with os.scandir(cur) as it:
                        for entry in it:
                            try:
                                if entry.is_symlink():
                                    continue
                                if entry.is_dir(follow_symlinks=False):
                                    stack.append(entry.path)
                                else:
                                    st = entry.stat(follow_symlinks=False)
                                    total_bytes += st.st_size
                                    if st.st_mtime > latest_ts:
                                        latest_ts = st.st_mtime
                                    if st.st_mtime < cutoff_ts:
                                        old_bytes += st.st_size
                                        old_count += 1
                            except OSError:
                                continue
                except OSError:
                    continue

            is_pure_cache = sub in ("cache", "traces", "logs", "audit-log")
            target_bytes = total_bytes if is_pure_cache else old_bytes
            size_mb = _fmt_mb(target_bytes)
            if size_mb < 5.0:
                continue

            desc = (
                f"纯缓存/日志目录（总计 {size_mb} MB），清理不影响对话与核心配置。"
                if is_pure_cache
                else f"仅清理 {older_than_days} 天前（{cutoff.strftime('%Y-%m-%d')} 之前）的 {old_count} 个旧文件，近期在用数据完整保留。"
            )
            results.append({
                "id": f"aged::{sp}::{0 if is_pure_cache else older_than_days}",
                "category": "aged",
                "risk": "yellow",
                "name": f"{label} → {sub}",
                "path": sp,
                "display_path": sanitize_path(sp),
                "size_mb": size_mb,
                "total_mb": _fmt_mb(total_bytes),
                "files": old_count if not is_pure_cache else -1,
                "latest": datetime.datetime.fromtimestamp(latest_ts).strftime("%Y-%m-%d") if latest_ts > 0 else None,
                "description": desc,
                "keep_root": True,
                "older_than_days": 0 if is_pure_cache else older_than_days,
                "is_recent": False,
            })

    results.sort(key=lambda x: x["size_mb"], reverse=True)
    return results


# ── 模块 3：🔴 大体积安装包与已安装大型软件 ────────────────────────────────────

def scan_installers(min_mb: int = 20) -> List[Dict[str, Any]]:
    home = os.path.expanduser("~")
    scan_dirs = [
        os.path.join(home, "Downloads"),
        os.path.join(home, "Desktop"),
    ]
    exts = {".exe", ".msi", ".apk", ".iso", ".zip", ".rar", ".7z"}
    min_bytes = min_mb * 1024 * 1024
    results = []

    for root in scan_dirs:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            # 限制扫描深度为 3 层，避免钻进解压后的巨大工程目录
            rel_depth = dirpath[len(root):].count(os.sep)
            if rel_depth >= 3:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", "__pycache__")]
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext not in exts:
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    st = os.stat(fp)
                    if st.st_size >= min_bytes:
                        results.append({
                            "id": f"file::{fp}",
                            "category": "installer",
                            "risk": "red",
                            "name": fn,
                            "path": fp,
                            "display_path": sanitize_path(fp),
                            "size_mb": _fmt_mb(st.st_size),
                            "latest": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d"),
                            "description": "位于下载或桌面的大体积安装包/压缩包，若已安装或已解压可安全移除。",
                            "keep_root": False,
                        })
                except OSError:
                    continue

    results.sort(key=lambda x: x["size_mb"], reverse=True)
    return results[:50]


def scan_installed_apps(limit: int = 30) -> List[Dict[str, Any]]:
    """读取 Windows 注册表已安装软件（按大小排序，支持唤起官方卸载程序）。"""
    hives = [
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    seen = set()
    apps = []

    for hive, subkey in hives:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        name_key = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name_key) as app_key:
                            def _val(vname):
                                try:
                                    return winreg.QueryValueEx(app_key, vname)[0]
                                except OSError:
                                    return None

                            display_name = _val("DisplayName")
                            uninstall_str = _val("UninstallString")
                            est_size = _val("EstimatedSize")
                            install_date = _val("InstallDate") or ""
                            if not display_name or not uninstall_str:
                                continue
                            if display_name in seen:
                                continue
                            seen.add(display_name)
                            size_mb = round(est_size / 1024, 1) if isinstance(est_size, int) and est_size > 0 else 0.0
                            if size_mb < 50.0:
                                continue
                            apps.append({
                                "name": str(display_name),
                                "size_mb": size_mb,
                                "install_date": str(install_date),
                                "uninstall_cmd": str(uninstall_str),
                            })
                    except OSError:
                        continue
        except OSError:
            continue

    apps.sort(key=lambda x: x["size_mb"], reverse=True)
    return apps[:limit]


# ── 安全清理执行器 ──────────────────────────────────────────────────────────────

def clean_items(items: List[Dict[str, Any]], use_recycle_bin: bool = True) -> Dict[str, Any]:
    """执行清理并返回释放空间与明细日志。"""
    freed_bytes = 0
    logs = []
    errors = 0

    for item in items:
        path = item.get("path", "")
        if not path or not os.path.exists(path):
            logs.append({"status": "skip", "name": item.get("name", path), "msg": "路径已不存在"})
            continue

        keep_root = bool(item.get("keep_root", False))
        older_than_days = int(item.get("older_than_days", 0) or 0)

        before_bytes = _dir_stats(path)["bytes"]

        try:
            if older_than_days > 0 and os.path.isdir(path):
                cutoff_ts = (datetime.datetime.now() - datetime.timedelta(days=older_than_days)).timestamp()
                deleted_cnt = 0
                for dirpath, _, filenames in os.walk(path, topdown=False):
                    for fn in filenames:
                        fp = os.path.join(dirpath, fn)
                        try:
                            if os.path.getmtime(fp) < cutoff_ts:
                                if use_recycle_bin:
                                    send_to_recycle_bin(fp)
                                else:
                                    os.remove(fp)
                                deleted_cnt += 1
                        except OSError:
                            pass
                    if dirpath != path:
                        try:
                            if not os.listdir(dirpath):
                                os.rmdir(dirpath)
                        except OSError:
                            pass
                after_bytes = _dir_stats(path)["bytes"]
                diff = max(0, before_bytes - after_bytes)
                freed_bytes += diff
                logs.append({
                    "status": "ok",
                    "name": item.get("name", path),
                    "freed_mb": _fmt_mb(diff),
                    "msg": f"按时间清理了 {deleted_cnt} 个旧文件（{_fmt_mb(diff)} MB）",
                })
            elif keep_root and os.path.isdir(path):
                for entry in os.listdir(path):
                    ep = os.path.join(path, entry)
                    try:
                        if use_recycle_bin:
                            send_to_recycle_bin(ep)
                        else:
                            if os.path.isdir(ep) and not os.path.islink(ep):
                                shutil.rmtree(ep, ignore_errors=True)
                            else:
                                os.remove(ep)
                    except OSError:
                        pass
                after_bytes = _dir_stats(path)["bytes"]
                diff = max(0, before_bytes - after_bytes)
                freed_bytes += diff
                msg = f"已清理 {_fmt_mb(diff)} MB"
                if after_bytes > 0:
                    msg += f"（剩余 {_fmt_mb(after_bytes)} MB 可能正在占用或需管理员权限）"
                logs.append({"status": "ok", "name": item.get("name", path), "freed_mb": _fmt_mb(diff), "msg": msg})
            else:
                ok = False
                if use_recycle_bin:
                    ok = send_to_recycle_bin(path)
                else:
                    if os.path.isdir(path) and not os.path.islink(path):
                        shutil.rmtree(path, ignore_errors=True)
                    else:
                        os.remove(path)
                    ok = not os.path.exists(path)
                after_bytes = _dir_stats(path)["bytes"] if os.path.exists(path) else 0
                diff = max(0, before_bytes - after_bytes)
                freed_bytes += diff
                if ok or diff > 0:
                    logs.append({
                        "status": "ok",
                        "name": item.get("name", path),
                        "freed_mb": _fmt_mb(diff),
                        "msg": f"已{'移入回收站' if use_recycle_bin else '删除'}（{_fmt_mb(diff)} MB）",
                    })
                else:
                    errors += 1
                    logs.append({
                        "status": "err",
                        "name": item.get("name", path),
                        "freed_mb": 0,
                        "msg": "权限不足或文件被占用，可点击右上角“以管理员身份重启”后再试",
                    })
        except Exception as exc:
            errors += 1
            logs.append({"status": "err", "name": item.get("name", path), "freed_mb": 0, "msg": str(exc)})

    return {
        "freed_mb": _fmt_mb(freed_bytes),
        "freed_gb": round(freed_bytes / (1024 ** 3), 2),
        "errors": errors,
        "logs": logs,
        "drives": get_drives_info(),
    }


def launch_uninstaller(uninstall_cmd: str) -> Dict[str, Any]:
    """调用软件官方卸载程序（安全，不暴力删除安装目录）。"""
    if not uninstall_cmd:
        return {"ok": False, "msg": "未找到有效的卸载命令"}
    try:
        subprocess.Popen(uninstall_cmd, shell=True)
        return {"ok": True, "msg": "已唤起官方卸载程序，请在弹出窗口中确认操作"}
    except Exception as exc:
        return {"ok": False, "msg": f"启动卸载程序失败：{exc}"}


def relaunch_as_admin() -> bool:
    """通过 Windows 官方 UAC 弹窗以管理员身份重新启动当前程序。"""
    try:
        script = os.path.abspath(sys.argv[0])
        params = f'"{script}"'
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
        return ret > 32
    except Exception:
        return False
