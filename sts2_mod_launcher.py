# -*- coding: utf-8 -*-
"""STS2 Mod Launcher - pre-launch mod selector with groups and presets.

Writes the game's real settings.save mod_list before launching, so both
Workshop mods (source=steam_workshop) and manual mods in <game>\mods
(source=mods_directory) are handled the same way as the game itself expects.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import uuid
import zlib
from ctypes import wintypes
from tkinter import messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

APP_NAME = "STS2 Mod Launcher"
STEAM_APP_ID = "2868840"
WORKSHOP_APP_ID = "2868840"

if getattr(sys, "frozen", False):
    # PyInstaller one-file unpacks __file__ into a temp _MEI folder; keep user
    # data next to the real EXE instead so config/backups survive restarts.
    HERE = os.path.dirname(os.path.abspath(sys.executable))
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "launcher_config.json")
BACKUP_DIR = os.path.join(HERE, "backups")
SHARE_PREFIX = "STS2P1:"
MAX_SHARE_BYTES = 32_768
ITEM_INSTALLED = 4
ITEM_NEEDS_UPDATE = 8
ITEM_SUBSCRIBED = 1
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
USER32 = ctypes.WinDLL("user32", use_last_error=True)
DISPLAY_PREF_NAME = "sts2_launcher_display.json"

# Three groups only: visuals, anything that changes a multiplayer run, and
# everything else (local tools/content). Unknown future mods default to local.
COSMETIC_HINTS = (
    "Skin", "Mesugaki", "ClymandSaru", "Orchis", "NecrobinderCardPortraits",
    "NecrobinderOstyAnimMod", "RegentFX", "LieRenTVmod", "AllialShopkeeper",
    "RTRsMoeifyMod", "Sts2SkinManager", "STS2-MesugakiRegentSkinFix",
    "STS2-OrchisNecrobinderSkinFix", "MSGK", "Mechaneko", "Anaer", "NeowSkin",
    "WatcherBeautified", "AncientWaifus", "AnimeWaifu", "StarRunes",
    "Merchant2Cute", "CrimsonBlade", "Nightveil", "Kaguya",
    "MoreIroncladAnimations", "MoreDefectAnimations", "MoreSilentAnimations",
    "MoreNecrobinderAnimations", "SkinChanger", "CardArt", "SyllableReplace",
    "RestSiteFondleCursorMod", "劣人", "奥契丝",
)
MULTIPLAYER_HINTS = (
    "Act4Heart", "Loadout", "Multiplayer", "DrawAndGuess", "ThrowPotionsAtArchitect",
    "CouchCoop", "WhoCarried", "AutoModSubscriber", "BetterSpire2", "ARAM",
    "Downfall", "TheWatcher", "Watcher", "AutoAnthonyology", "LexNinja",
    "MultiplayerLimitBreak", "CombatSolver", "RandomForeseer",
)
LOCAL_HINTS = (
    "SpireAdvisor", "BaseLib", "JmcModLib", "LoadOrderManager", "QuickRestart",
    "BetterSaveSlots", "MintySpire2", "ModConfig", "UnifiedSavePath", "SpeedX",
    "RouteSuggest", "ImportVanillaSaves", "QuickSL", "DebugConsole", "Skada",
    "MinionLib", "SignatureLib", "BetterModMenu", "RitsuLib", "ModTheSpire2",
    "CombatSolver", "RandomForeseer", "intentgraph2",
)

# Curated Chinese names for the mods currently installed. Anything not listed
# here falls back to a word-by-word translation, and the user can override any
# name from the GUI.
NAME_TRANSLATIONS = {
    "spireadvisor": "尖塔顾问 SpireAdvisor",
    "act4heart": "第四幕·结局（腐化之心）",
    "baselib": "基础库 BaseLib",
    "baselibcompatibilityhelper": "BaseLib 兼容助手",
    "bettersaveslots": "增强存档槽",
    "intentgraph2": "意图图谱 2",
    "jmcmodlib": "JMC Mod 库",
    "lierentvmod": "劣人TV 皮肤",
    "loadordermanager": "加载顺序管理器",
    "loadout": "配装 Loadout",
    "sts2-mesugakiregentskinfix": "萌化储君皮肤修复",
    "mesugaki": "萌化储君皮肤",
    "mintyspire2": "薄荷尖塔 2",
    "necrobindercardportraits": "亡灵契约师卡面",
    "necrobinderostyanimmod": "亡灵契约师·奥斯提攻击动画",
    "sts2-orchisnecrobinderskinfix": "奥契丝/洛伊德皮肤修复",
    "orchisnecrobinderskinmod": "奥契丝与洛伊德皮肤（含奥斯提）",
    "奥契丝/orchis necrobinder skin": "奥契丝亡灵契约师皮肤",
    "quickrestart": "快速重开",
    "restsitefondlecursormod": "营地抚摸光标",
    "sts2-ritsulib": "Ritsu 基础库",
    "rtrsmoeifymod_ancients": "远古角色萌化",
    "slaythespire2.lan.multiplayer.reforged": "局域网联机（重铸版）",
    "sts2skinmanager": "皮肤管理器",
    "regentfx": "储君特效",
    "drawandguessmod": "你画瓦猜",
    "ClymandSaru_jasmine_q": "加丝敏 Q 版",
    "ClymandSaru_zhubao_q": "猪煲 Q 版",
    "throwpotionsatarchitect": "向建筑师投掷药水",
    "combatsolver": "战斗路线求解器",
    "allialshopkeeper": "白毛女商人",
    "randomforeseer": "随机数预知",
    "modthespire2": "模组启动器 2",
    "ritsulib": "Ritsu 基础库",

    # ---- 工坊 / Nexus 热门 Mod（按常见 ID 或英文名称匹配）----
    "betterspire2": "增强尖塔 2（QoL 合集）",
    "speedx": "加速 SpeedX",
    "modconfig": "Mod 配置框架",
    "mod config": "Mod 配置框架",
    "皮皮配置: modconfig": "Mod 配置框架",
    "unifiedsavepath": "统一存档路径",
    "unified save path": "统一存档路径",
    "route suggest": "地图路线建议",
    "routesuggest": "地图路线建议",
    "revert anthony": "卡牌数值回退 Anthony",
    "debugconsole": "调试控制台",
    "debug console": "调试控制台",
    "skada": "Skada 伤害统计",
    "皮皮统计: skada": "Skada 伤害统计",
    "who carried? 2.0 – co-op stats, run history & awards [en/cn/de]": "谁 Carry 了 2.0（联机统计/战绩/成就）",
    "who carried?": "谁 Carry 了（联机统计）",
    "aram: mayhem": "ARAM 大乱斗（海克斯符文）",
    "aram: mayhem: extra expansion pack": "ARAM 大乱斗扩展包",
    "star runes (별의 룬 · 星之符文)": "星之符文",
    "star runes": "星之符文",
    "regent fx omnistar": "储君特效·万象辉星",
    "downfall - classic": "经典陨落（一代 Boss 角色）",
    "the watcher": "观者（角色 Mod）",
    "watcher": "观者",
    "watcher beautified": "观者美化包",
    "观者 美化版 watcher beautified": "观者美化包",
    "ancients awakened": "先古之民觉醒",
    "better mod menu": "增强 Mod 菜单",
    "skin changer": "皮肤切换器",
    "merchant2cuteii": "商人娘化 II",
    "crimson blade valkyrie（ironclad skin/cardart）": "绯红之刃女武神（铁甲皮肤/卡图）",
    "nightveil nekoninja（silent skin/cardart）": "夜幕猫忍（静默猎手皮肤/卡图）",
    "fool syllable replace": "愚者音效与卡牌替换",
    "愚者音效和卡牌替换 / fool syllable replace": "愚者音效与卡牌替换",
    "mechaneko defect skin": "机械猫故障机器人皮肤",
    "anaer silent skin": "劣人静默猎手皮肤",
    "anaer necrobinder skin": "劣人亡灵契约师皮肤",
    "anaer regent skin": "劣人储君皮肤",
    "neowskin": "Neow 皮肤",
    "卡面娘化 - 储君": "储君卡面娘化",
    "卡面替换 - 亡灵契约师": "亡灵契约师卡面替换",
    "quick sl (multiplayer / controller / configurable hotkey support)": "快速 SL（联机/手柄/自定义快捷键）",
    "quick sl": "快速 SL",
    "[live mode] kaguyasilentravenskin": "辉夜鸦疫静默猎手皮肤（直播模式）",
    "东尼算法 auto-anthonyology": "东尼算法（随机卡效果）",
    "auto-anthonyology": "东尼算法（随机卡效果）",
    "automodsubscriber": "Mod 自动订阅同步",
    "ancientwaifus": "先古之民娘化",
    "multiplayer limit break": "多人人数上限突破（16 人）",
    "minionlib": "随从库 MinionLib",
    "signaturelib": "签名卡图库 SignatureLib",
    "lexninja2": "忍者 Lex（新角色）",
    "anime waifu silent": "二次元猎宝（静默猎手卡图）",
    "rtrsmoeifymod_monsters_part": "怪物娘化",
    "rtrsmoeifymod_ancients_part": "先古之民娘化",
    "more ironclad animations": "更多铁甲战士动画",
    "more defect animations": "更多故障机器人动画",
    "more silent animations": "更多静默猎手动画",
    "more necrobinder animations": "更多亡灵契约师动画",
    "more ironclad animations | 更多铁甲战士动画": "更多铁甲战士动画",
    "more defect animations | 更多机器人动画": "更多故障机器人动画",
    "more silent animations | 更多猎人动画": "更多静默猎手动画",
    "more necrobinder animations | 更多骨妹动画": "更多亡灵契约师动画",
    "import vanilla saves": "导入原版存档",
    "couch co-op": "同屏合作 Couch Co-op",
    "relic statistics and details": "遗物统计与详情",
    "potion rarity display": "药水稀有度显示",
    "relic rarity display": "遗物稀有度显示",
    "keyboard quick use": "键盘快速使用",
    "multi hit damage total": "多段伤害总计",
    "training room": "训练区",
    "keyword filter": "关键词筛选",
    "radio station": "电台音乐",
    "bettersovereignblade": "增强储君 Sovereign Blade",
    "msgk_regent": "萌化储君皮肤",
    "quick restart 2": "快速重开 2",
}

WORD_TRANSLATIONS = {
    "Manager": "管理器", "Skin": "皮肤", "Library": "库", "Lib": "库",
    "Helper": "助手", "Mod": "模组", "Card": "卡牌", "Portraits": "立绘",
    "Anim": "动画", "Quick": "快速", "Restart": "重开", "Better": "增强",
    "Save": "存档", "Slots": "槽", "Combat": "战斗", "Solver": "求解器",
    "Random": "随机", "Loadout": "配装", "Intent": "意图", "Graph": "图谱",
    "Shopkeeper": "商人", "Multiplayer": "多人联机", "Reforged": "重铸",
    "Advisor": "顾问", "Damage": "伤害", "Meter": "统计", "Remove": "移除",
    "Limit": "上限", "Player": "玩家", "Unified": "统一", "Path": "路径",
    "Fix": "修复", "Compatibility": "兼容",

    # ---- 杀戮尖塔 2 专有名词 / 社区常用词 ----
    "Ironclad": "铁甲战士", "Silent": "静默猎手", "Defect": "故障机器人",
    "Regent": "储君", "Necrobinder": "亡灵契约师", "Fool": "愚者",
    "Watcher": "观者", "Ancient": "先古之民", "Ancients": "先古之民",
    "Neow": "Neow", "Ascension": "进阶", "Relic": "遗物", "Potion": "药水",
    "CardArt": "卡图", "Card Art": "卡图", "Deck": "牌库", "DrawPile": "抽牌堆",
    "DiscardPile": "弃牌堆", "Map": "地图", "Boss": "Boss", "Elite": "精英",
    "Shop": "商店", "Merchant": "商人", "Campfire": "营地", "RestSite": "休息点",
    "Orb": "充能球", "Curse": "诅咒", "Dread": "恐惧模式", "Blitz": "闪电战",
    "Daily": "每日挑战", "Run": "对局", "Act": "幕", "Enemy": "敌人",
    "Minion": "随从", "Waifu": "娘化", "Beautified": "美化版",
    "Replace": "替换", "Sound": "音效", "Animation": "动画", "Animations": "动画",
    "Live Mode": "直播模式", "Auto": "自动", "Suggest": "建议",
    "Import": "导入", "Vanilla Saves": "原版存档", "Vanilla": "原版",
    "Config": "配置", "Menu": "菜单", "Framework": "框架",
    "Rune": "符文", "Runes": "符文", "Hextech": "海克斯",
    "Co-op": "合作", "Controller": "手柄", "Hotkey": "快捷键",
    "Stats": "统计", "History": "历史", "Awards": "成就",
    "Block": "格挡", "Energy": "能量", "Spire": "尖塔",
    "Card Pack": "卡包", "CardPack": "卡包", "Expansion": "扩展包",
    "Pack": "包", "More": "更多", "Extra": "额外", "Minions": "随从",
    "Orchis": "奥契丝", "LieRen": "劣人", "Anaer": "劣人",
    "Osty": "奥斯提", "Lloyd": "洛伊德",
}


def mod_key(mod: dict) -> str:
    return f"{mod['id']}||{mod['source']}"


def key_parts(raw: str) -> tuple[str, str]:
    mod_id, source = raw.split("||", 1)
    return mod_id.casefold(), source


def translated_name(mod: dict, config: dict) -> str:
    alias = config.get("aliases", {}).get(mod_key(mod))
    if alias:
        return alias
    if not config.get("translate_enabled", False):
        return mod["name"]
    overrides = config.get("translations", {}) or {}
    override = overrides.get(mod["id"]) or overrides.get(mod["id"].casefold())
    if override:
        return override
    curated = (
        NAME_TRANSLATIONS.get(mod["id"])
        or NAME_TRANSLATIONS.get(mod["id"].casefold())
        or NAME_TRANSLATIONS.get(mod["name"])
        or NAME_TRANSLATIONS.get(mod["name"].casefold())
    )
    if curated:
        return curated
    text = mod["name"]
    for english, chinese in WORD_TRANSLATIONS.items():
        text = re.sub(rf"\b{re.escape(english)}\b", chinese, text, flags=re.IGNORECASE)
    return text


def workshop_id(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    if not re.fullmatch(r"[1-9][0-9]{0,19}", str(value)):
        return None
    item = int(value)
    return item if item <= 0xFFFFFFFFFFFFFFFF else None


def preset_workshop_items(mods: list[dict], order: list[str]) -> dict:
    selected = set(order)
    return {
        mod_key(mod): {"item": str(mod["workshop_id"]), "title": mod["name"][:180]}
        for mod in mods if mod_key(mod) in selected and mod.get("workshop_id")
    }


def encode_preset(name: str, order: list[str], workshop: dict | None = None) -> str:
    data = {"name": name, "order": order}
    if workshop:
        data["workshop"] = workshop
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_SHARE_BYTES:
        raise ValueError("预设太大，无法生成分享码。")
    return SHARE_PREFIX + base64.urlsafe_b64encode(zlib.compress(payload)).decode("ascii").rstrip("=")


def decode_preset(code: str) -> tuple[str, list[str], dict]:
    code = code.strip()
    if not code.startswith(SHARE_PREFIX) or len(code) > MAX_SHARE_BYTES * 2:
        raise ValueError("分享码格式不正确。")
    token = code[len(SHARE_PREFIX):]
    try:
        compressed = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        decoder = zlib.decompressobj()
        payload = decoder.decompress(compressed, MAX_SHARE_BYTES + 1)
        if len(payload) > MAX_SHARE_BYTES or not decoder.eof or decoder.unused_data:
            raise ValueError
        data = json.loads(payload)
        name, order = data["name"], data["order"]
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 80 or not isinstance(order, list):
            raise ValueError
        for key in order:
            if not isinstance(key, str) or key.count("||") != 1:
                raise ValueError
            mod_id, source = key.split("||")
            if not mod_id.strip() or source not in {"mods_directory", "steam_workshop"}:
                raise ValueError
        workshop = {}
        metadata = data.get("workshop", {})
        if not isinstance(metadata, dict):
            raise ValueError
        for key in order:
            entry = metadata.get(key)
            if not key.endswith("||steam_workshop") or not isinstance(entry, dict):
                continue
            item = workshop_id(entry.get("item"))
            title = entry.get("title")
            if item is not None:
                workshop[key] = {"item": str(item), "title": title[:180] if isinstance(title, str) else ""}
    except (KeyError, TypeError, ValueError, zlib.error) as exc:
        raise ValueError("分享码损坏或超出支持的长度。") from exc
    return name.strip(), list(dict.fromkeys(order)), workshop


def match_shared_order(order: list[str], mods: list[dict]) -> tuple[list[str], list[str]]:
    exact = {key_parts(mod_key(mod)): mod_key(mod) for mod in mods}
    by_id: dict[str, list[str]] = {}
    for (mod_id, _source), key in exact.items():
        by_id.setdefault(mod_id, []).append(key)
    matched, missing = [], []
    for raw in order:
        key = key_parts(raw)
        options = by_id.get(key[0], [])
        local_key = exact.get(key) or (options[0] if len(options) == 1 else None)
        if local_key is None:
            missing.append(raw)
        elif local_key not in matched:
            matched.append(local_key)
    return matched, missing


# ---------------------------------------------------------------- detection
def detect_game_dir() -> str:
    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Steam", "steamapps", "common", "Slay the Spire 2"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Steam", "steamapps", "common", "Slay the Spire 2"),
    ]
    for drive in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        candidates.append(os.path.join(f"{drive}:\\", "steamapps", "common", "Slay the Spire 2"))
        candidates.append(os.path.join(f"{drive}:\\", "Steam", "steamapps", "common", "Slay the Spire 2"))
        candidates.append(os.path.join(f"{drive}:\\", "apps", "steam", "steamapps", "common", "Slay the Spire 2"))
    seen = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        if os.path.isfile(os.path.join(path, "SlayTheSpire2.exe")):
            return path
    raise RuntimeError("找不到 Slay the Spire 2 安装目录")


def steamapps_from_game_dir(game_dir: str) -> str:
    common_dir = os.path.dirname(game_dir)
    return os.path.dirname(common_dir)


def game_profile_root() -> str:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("找不到 APPDATA 环境变量")
    return os.path.join(appdata, "SlayTheSpire2")


def find_settings_file() -> str:
    root = game_profile_root()
    best_path, best_mtime = None, -1.0
    for dirpath, _dirnames, filenames in os.walk(root):
        if "settings.save" in filenames:
            path = os.path.join(dirpath, "settings.save")
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if mtime > best_mtime:
                best_path, best_mtime = path, mtime
    if not best_path:
        raise RuntimeError("找不到 settings.save，请先正常启动一次游戏")
    return best_path


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
        ("image", wintypes.WCHAR * 260),
    ]


KERNEL32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
KERNEL32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
KERNEL32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
KERNEL32.Process32NextW.argtypes = KERNEL32.Process32FirstW.argtypes
KERNEL32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
KERNEL32.OpenProcess.restype = wintypes.HANDLE
KERNEL32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
KERNEL32.WaitForSingleObject.restype = wintypes.DWORD
KERNEL32.CloseHandle.argtypes = (wintypes.HANDLE,)


def game_pids() -> set[int]:
    snapshot = KERNEL32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        pids = set()
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        found = KERNEL32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            if entry.image.casefold() == "slaythespire2.exe":
                pids.add(entry.pid)
            found = KERNEL32.Process32NextW(snapshot, ctypes.byref(entry))
        error = ctypes.get_last_error()
        if error != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(error)
        return pids
    finally:
        KERNEL32.CloseHandle(snapshot)


def is_game_running() -> bool:
    return bool(game_pids())


# ------------------------------------------------------------------- scanning
def read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except Exception:
        return None


def scan_mods(game_dir: str, steamapps: str) -> list[dict]:
    roots = [
        (os.path.join(game_dir, "mods"), "mods_directory"),
        (os.path.join(steamapps, "workshop", "content", WORKSHOP_APP_ID), "steam_workshop"),
    ]
    found: dict[tuple[str, str], dict] = {}
    for root, source in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, filenames in os.walk(root):
            for filename in filenames:
                if not filename.lower().endswith(".json"):
                    continue
                path = os.path.join(dirpath, filename)
                data = read_json(path)
                if not isinstance(data, dict):
                    continue
                mod_id = data.get("id")
                if not isinstance(mod_id, str) or not mod_id.strip():
                    continue
                mod_id = mod_id.strip()
                key = (mod_id.casefold(), source)
                if key in found:
                    continue
                name = data.get("name") or mod_id
                if not isinstance(name, str) or not name.strip():
                    name = mod_id
                # The released SpireAdvisor zip has a mojibake en-dash in its name.
                name = name.replace("鈥?", " - ").replace("鈥", "-").strip()
                deps = data.get("dependencies") or []
                dep_ids = []
                if isinstance(deps, list):
                    for dep in deps:
                        if isinstance(dep, str):
                            dep_ids.append(dep.strip())
                        elif isinstance(dep, dict) and isinstance(dep.get("id"), str) and not dep.get("optional"):
                            dep_ids.append(dep["id"].strip())
                found[key] = {
                    "id": mod_id,
                    "name": name,
                    "source": source,
                    "workshop_id": workshop_id(os.path.relpath(path, root).split(os.sep)[0])
                    if source == "steam_workshop" else None,
                    "manifest": path,
                    "description": data.get("description") if isinstance(data.get("description"), str) else "",
                    "version": str(data.get("version") or ""),
                    "deps": list(dict.fromkeys(dep for dep in dep_ids if dep)),
                    "affects_gameplay": bool(data.get("affects_gameplay", False)),
                }
    return sorted(found.values(), key=lambda m: (m["source"], m["name"].casefold(), m["id"].casefold()))


def dependency_warnings(mods: list[dict], enabled: set[str]) -> list[str]:
    installed = {mod["id"].casefold() for mod in mods}
    enabled_ids = {mod_id.casefold() for mod_id in enabled}
    warnings = []
    for mod in mods:
        if mod["id"].casefold() not in enabled_ids:
            continue
        for dep in mod["deps"]:
            dep_id = dep.casefold()
            if dep_id not in enabled_ids:
                status = "未启用" if dep_id in installed else "未安装"
                warnings.append(f"{mod['name']} → {dep}（{status}）")
    return list(dict.fromkeys(warnings))


def mod_snapshot(mods: list[dict]) -> dict:
    snapshot = {}
    for mod in mods:
        manifest = mod["manifest"]
        files = {}
        try:
            with os.scandir(os.path.dirname(manifest)) as neighbors:
                for entry in neighbors:
                    if entry.path == manifest or entry.name.lower().endswith((".dll", ".pck")):
                        info = entry.stat(follow_symlinks=False)
                        files[entry.name] = [info.st_mtime_ns, info.st_size]
        except OSError:
            continue
        snapshot[mod_key(mod)] = {"name": mod["name"], "version": mod["version"], "files": files}
    return snapshot


def snapshot_changes(before: dict, after: dict) -> list[str]:
    lines = []
    for key, new in after.items():
        old = before.get(key)
        if old is None:
            lines.append(f"新增　{new['name']}")
        elif old != new:
            version = f"（{old['version']} → {new['version']}）" if old["version"] != new["version"] else ""
            lines.append(f"更新　{new['name']}{version}")
    for key, old in before.items():
        if key not in after:
            lines.append(f"移除或暂不可读　{old['name']}")
    return lines


def workshop_cache(steamapps: str) -> dict[int, tuple[str, str]]:
    path = os.path.join(steamapps, "workshop", f"appworkshop_{WORKSHOP_APP_ID}.acf")
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            content = handle.read(2_000_000)
    except OSError:
        return {}
    installed, latest = {}, {}
    for section, items in re.findall(r'"(WorkshopItemsInstalled|WorkshopItemDetails)"\s*\{((?:[^{}]|\{[^{}]*\})*)\}', content):
        for raw_id, fields in re.findall(r'"([0-9]+)"\s*\{([^{}]*)\}', items):
            item = workshop_id(raw_id)
            values = dict(re.findall(r'"(manifest|latest_manifest)"\s*"([0-9]+)"', fields))
            if item is not None and section == "WorkshopItemsInstalled":
                installed[item] = values.get("manifest", "")
            if item is not None and section == "WorkshopItemDetails":
                latest[item] = values.get("latest_manifest", "")
    return {item: (version, latest.get(item, "")) for item, version in installed.items()}


def update_notices(
    mods: list[dict], current: dict, noticed: dict, steam_states: dict, cache: dict, acknowledged: dict,
) -> list[dict]:
    notices = []
    for mod in mods:
        key = mod_key(mod)
        item = mod.get("workshop_id")
        old, new = noticed.get(key), current.get(key)
        installed, latest = cache.get(item, ("", ""))
        pending = bool(steam_states.get(item, 0) & ITEM_NEEDS_UPDATE)
        pending = pending or bool(installed and latest and installed != latest)
        if pending:
            version = latest if installed and latest and installed != latest else installed
            token = version or json.dumps(new, sort_keys=True, ensure_ascii=False)
            if acknowledged.get(str(item)) != token:
                notices.append({"key": key, "name": mod["name"], "status": "工坊有待下载更新",
                                "item": item, "token": token, "local": new})
        elif old is not None and new is not None and old != new:
            versions = f" {old['version']} → {new['version']}" if old["version"] != new["version"] else ""
            notices.append({"key": key, "name": mod["name"], "status": "本地文件已更新" + versions,
                            "item": None, "token": None, "local": new})
    return notices


class SteamCallback(ctypes.Structure):
    _fields_ = [
        ("user", ctypes.c_int32), ("kind", ctypes.c_int32),
        ("data", ctypes.c_void_p), ("size", ctypes.c_int32),
    ]


_STEAM_LOCK = threading.Lock()


class SteamWorkshop:
    """Use the Steamworks library shipped with this copy of the game."""

    def __init__(self, game_dir: str):
        self.dll_path = os.path.join(game_dir, "data_sts2_windows_x86_64", "steam_api64.dll")
        self.initialized = False

    def _bind(self, name: str, result, *arguments):
        function = getattr(self.api, "SteamAPI_" + name)
        function.restype = result
        function.argtypes = arguments
        return function

    def _interface(self, name: str, versions: range):
        for version in versions:
            export = f"Steam{name}_v{version:03}"
            if hasattr(self.api, "SteamAPI_" + export):
                instance = self._bind(export, ctypes.c_void_p)()
                if instance:
                    return instance
        raise RuntimeError(f"当前 Steam 客户端无法连接 {name} 接口。")

    def __enter__(self):
        if not _STEAM_LOCK.acquire(timeout=1):
            raise RuntimeError("Steam 正在处理上一个请求，请稍后再试。")
        self.old_app = os.environ.get("SteamAppId")
        try:
            if self.old_app and self.old_app != STEAM_APP_ID:
                raise RuntimeError("当前 Steam 会话对应其他游戏。")
            os.environ["SteamAppId"] = STEAM_APP_ID
            self.api = ctypes.CDLL(self.dll_path)
            error = ctypes.create_string_buffer(1024)
            if self._bind("InitFlat", ctypes.c_int32, ctypes.c_void_p)(error) != 0:
                raise RuntimeError("无法连接 Steam，请确认客户端已运行并在线。")
            self.initialized = True
            self.ugc = self._interface("UGC", range(30, 15, -1))
            self.user = self._interface("User", range(30, 19, -1))
            self.pipe = self._bind("GetHSteamPipe", ctypes.c_int32)()
            self._bind("ManualDispatch_Init", None)()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, exc_type, exc, traceback):
        try:
            if self.initialized:
                self._bind("Shutdown", None)()
        finally:
            if self.old_app is None:
                os.environ.pop("SteamAppId", None)
            else:
                os.environ["SteamAppId"] = self.old_app
            _STEAM_LOCK.release()

    def states(self, items: list[int]) -> dict[int, int]:
        get_state = self._bind("ISteamUGC_GetItemState", ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint64)
        return {item: get_state(self.ugc, item) for item in items}

    def _call_results(self, handles: dict[int, int], timeout: float) -> dict[int, bytes]:
        pending = {handle: kind for handle, kind in handles.items() if handle}
        if not pending:
            return {}
        frame = self._bind("ManualDispatch_RunFrame", None, ctypes.c_int32)
        next_callback = self._bind("ManualDispatch_GetNextCallback", ctypes.c_bool,
                                   ctypes.c_int32, ctypes.POINTER(SteamCallback))
        free_callback = self._bind("ManualDispatch_FreeLastCallback", None, ctypes.c_int32)
        get_result = self._bind("ManualDispatch_GetAPICallResult", ctypes.c_bool, ctypes.c_int32,
                                ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32,
                                ctypes.POINTER(ctypes.c_bool))
        results = {}
        callback = SteamCallback()
        deadline = time.monotonic() + timeout
        while pending and time.monotonic() < deadline:
            frame(self.pipe)
            while next_callback(self.pipe, ctypes.byref(callback)):
                try:
                    if callback.kind != 703 or callback.size < 16:  # SteamAPICallCompleted_t
                        continue
                    handle, kind, size = struct.unpack("<QiI", ctypes.string_at(callback.data, 16))
                    if pending.pop(handle, None) != kind or not 0 < size < 65536:
                        continue
                    buffer = ctypes.create_string_buffer(size)
                    failed = ctypes.c_bool()
                    if get_result(self.pipe, handle, buffer, size, kind, ctypes.byref(failed)) and not failed.value:
                        results[handle] = buffer.raw
                finally:
                    free_callback(self.pipe)
            if pending:
                time.sleep(0.04)
        return results

    def _verify_items(self, items: list[int]) -> set[int]:
        u64, u32, ptr = ctypes.c_uint64, ctypes.c_uint32, ctypes.c_void_p
        create = self._bind("ISteamUGC_CreateQueryUGCDetailsRequest", u64, ptr, ctypes.POINTER(u64), u32)
        send = self._bind("ISteamUGC_SendQueryUGCRequest", u64, ptr, u64)
        result = self._bind("ISteamUGC_GetQueryUGCResult", ctypes.c_bool, ptr, u64, u32, ptr)
        release = self._bind("ISteamUGC_ReleaseQueryUGCRequest", ctypes.c_bool, ptr, u64)
        ids = (u64 * len(items))(*items)
        query = create(self.ugc, ids, len(items))
        if query in (0, 0xFFFFFFFFFFFFFFFF):
            raise RuntimeError("Steam 无法建立工坊查询。")
        try:
            call = send(self.ugc, query)
            data = self._call_results({call: 3401}, 7).get(call, b"")  # SteamUGCQueryCompleted_t
            if len(data) < 16:
                raise RuntimeError("Steam 未返回工坊条目信息。")
            response_query, status, count = struct.unpack_from("<QiI", data)
            if response_query != query or status != 1:
                raise RuntimeError("工坊条目查询失败。")
            verified = set()
            wanted = set(items)
            for index in range(min(count, len(items))):
                # Read the fixed SteamUGCDetails_t header; reserve space for the SDK's
                # description, tag, and filename storage that follows it.
                details = ctypes.create_string_buffer(32768)
                if result(self.ugc, query, index, details):
                    item, ok, _kind, _creator, consumer = struct.unpack_from("<QiiII", details)
                    if item in wanted and ok == 1 and consumer == int(WORKSHOP_APP_ID):
                        verified.add(item)
            return verified
        finally:
            release(self.ugc, query)

    def download(self, items: list[int], subscribe: bool) -> dict[int, tuple[bool, str]]:
        is_online = self._bind("ISteamUser_BLoggedOn", ctypes.c_bool, ctypes.c_void_p)
        if not is_online(self.user):
            raise RuntimeError("Steam 当前离线。请联网后重试。")
        verified = self._verify_items(items)
        results = {item: (False, "无法确认它属于《杀戮尖塔 2》工坊") for item in items if item not in verified}
        states = self.states([item for item in items if item in verified])
        add = self._bind("ISteamUGC_SubscribeItem", ctypes.c_uint64, ctypes.c_void_p, ctypes.c_uint64)
        get = self._bind("ISteamUGC_DownloadItem", ctypes.c_bool, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_bool)
        subscriptions = {}
        for item, state in states.items():
            if subscribe and not state & ITEM_SUBSCRIBED:
                call = add(self.ugc, item)
                if call:
                    subscriptions[call] = item
                else:
                    results[item] = (False, "Steam 未接受订阅请求")
            elif subscribe and state & ITEM_INSTALLED and not state & ITEM_NEEDS_UPDATE:
                results[item] = (True, "当前已安装，无待下载更新")
            else:
                accepted = bool(get(self.ugc, item, False))
                results[item] = (accepted, "已提交 Steam 下载" if accepted else "Steam 未接受下载请求")
        # SubscribeItem schedules the download itself, once Steam confirms the subscription.
        responses = self._call_results(dict.fromkeys(subscriptions, 1313), 7)
        for call, item in subscriptions.items():
            reply = responses.get(call, b"")
            if len(reply) >= 16:
                ok, confirmed = struct.unpack_from("<i4xQ", reply)
                accepted = ok == 1 and confirmed == item
                results[item] = (accepted, "已订阅，等待 Steam 下载" if accepted else f"Steam 订阅失败（{ok}）")
            else:
                results[item] = (False, "已发送订阅请求，Steam 尚未确认")
        return results


def enabled_ids_from_settings(settings_path: str) -> set[str]:
    data = read_json(settings_path) or {}
    entries = (((data.get("mod_settings") or {}).get("mod_list")) or [])
    result = set()
    for entry in entries:
        if isinstance(entry, dict) and entry.get("is_enabled") and isinstance(entry.get("id"), str):
            result.add(entry["id"])
    return result


# ------------------------------------------------------------------ settings
def backup_settings(settings_path: str) -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(BACKUP_DIR, f"settings.save.{stamp}.bak")
    counter = 1
    while os.path.exists(dest):
        dest = os.path.join(BACKUP_DIR, f"settings.save.{stamp}_{counter}.bak")
        counter += 1
    shutil.copy2(settings_path, dest)
    backups = sorted(
        (os.path.join(BACKUP_DIR, name) for name in os.listdir(BACKUP_DIR) if name.startswith("settings.save.")),
        key=os.path.getmtime,
    )
    for old in backups[:-20]:
        try:
            os.remove(old)
        except OSError:
            pass
    return dest


def apply_settings(
    settings_path: str,
    mods: list[dict],
    enabled: set[str],
    vanilla: bool = False,
    order: list[str] | None = None,
) -> tuple[str, int, int]:
    """Rewrite settings.save mod_list. Returns (backup_path, enabled_count, total_count)."""
    data = read_json(settings_path)
    if not isinstance(data, dict):
        raise RuntimeError("settings.save 无法解析为 JSON")
    mod_settings = data.get("mod_settings")
    if not isinstance(mod_settings, dict):
        mod_settings = {}
        data["mod_settings"] = mod_settings
    old_list = mod_settings.get("mod_list")
    if not isinstance(old_list, list):
        old_list = []
    mod_by_key = {(m["id"].casefold(), m["source"]): m for m in mods}

    def make_entry(mod: dict) -> dict:
        return {
            "id": mod["id"],
            "is_enabled": (not vanilla) and mod["id"] in enabled,
            "source": mod["source"],
        }

    if order is None:
        order = []
        for entry in old_list:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and isinstance(entry.get("source"), str):
                order.append(f"{entry['id']}||{entry['source']}")

    new_list: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for raw in order:
        if not isinstance(raw, str) or "||" not in raw:
            continue
        key = key_parts(raw)
        mod = mod_by_key.get(key)
        if mod is None or key in seen:
            continue
        new_list.append(make_entry(mod))
        seen.add(key)

    # Newly discovered mods are appended after their declared dependencies.
    for mod in mods:
        key = (mod["id"].casefold(), mod["source"])
        if key in seen:
            continue
        entry = make_entry(mod)
        dep_positions = [
            index for index, existing in enumerate(new_list)
            if isinstance(existing.get("id"), str)
            and any(existing["id"].casefold() == dep.casefold() for dep in mod.get("deps", []))
        ]
        if dep_positions:
            new_list.insert(max(dep_positions) + 1, entry)
        else:
            new_list.append(entry)
        seen.add(key)

    # Preserve entries for mods that are no longer installed, so a temporarily
    # unsubscribed Workshop item does not silently disappear from settings.
    for entry in old_list:
        if not isinstance(entry, dict):
            continue
        mod_id = entry.get("id")
        source = entry.get("source")
        if not isinstance(mod_id, str) or not isinstance(source, str):
            continue
        key = (mod_id.casefold(), source)
        if key in seen:
            continue
        copied = dict(entry)
        if vanilla:
            copied["is_enabled"] = False
        new_list.append(copied)
        seen.add(key)
    mod_settings["mod_list"] = new_list
    mod_settings["mods_enabled"] = bool(new_list) and any(e.get("is_enabled") for e in new_list)
    backup = backup_settings(settings_path)
    write_json(settings_path, data)
    on_count = sum(1 for e in new_list if e.get("is_enabled"))
    return backup, on_count, len(new_list)


def original_steam_command(arguments: list[str]) -> list[str] | None:
    if "--steam-entry" not in arguments:
        return None
    command = arguments[arguments.index("--steam-entry") + 1:]
    if (
        not command or not os.path.isabs(command[0])
        or os.path.basename(command[0]).casefold() != "slaythespire2.exe"
        or not os.path.isfile(command[0])
    ):
        raise ValueError('Steam 启动参数缺少原版游戏命令。请使用「Steam 启动入口」复制完整设置。')
    return command


def launch_game(game_dir: str, steam_command: list[str] | None = None):
    if steam_command:
        # Steam already created this session. Launch its original command in the same session.
        return subprocess.Popen(steam_command, cwd=game_dir)
    uri = f"steam://rungameid/{STEAM_APP_ID}"
    try:
        os.startfile(uri)
    except OSError as exc:
        raise RuntimeError("无法打开 Steam。请先启动 Steam 客户端。") from exc


def handoff_path() -> str:
    return os.path.join(os.path.dirname(CONFIG_PATH), ".steam-launch-request.json")


def handoff_identity(game_dir: str, settings_path: str) -> dict:
    with open(settings_path, "rb") as handle:
        checksum = hashlib.sha256(handle.read()).hexdigest()
    return {
        "game": os.path.normcase(os.path.abspath(game_dir)),
        "save": os.path.normcase(os.path.abspath(settings_path)),
        "checksum": checksum,
    }


def consume_handoff(game_dir: str, settings_path: str) -> bool:
    path = handoff_path()
    receipt = path + "." + uuid.uuid4().hex
    try:
        os.replace(path, receipt)
    except FileNotFoundError:
        return False
    try:
        request = read_json(receipt)
        if not isinstance(request, dict):
            return False
        try:
            if not 0 <= time.time() - request["time"] < 30:
                return False
            pid = request["pid"]
            if not isinstance(pid, int) or not 0 < pid <= 0xFFFFFFFF:
                return False
            requesting_process = KERNEL32.OpenProcess(0x00100000, False, pid)
            if not requesting_process:
                return False
            try:
                requester_alive = KERNEL32.WaitForSingleObject(requesting_process, 0) == 0x102
            finally:
                KERNEL32.CloseHandle(requesting_process)
            return requester_alive and request["identity"] == handoff_identity(game_dir, settings_path)
        except (KeyError, TypeError, ValueError, OSError):
            return False
    finally:
        os.unlink(receipt)


# -------------------------------------------------------------------- config
def config_order_from_settings(settings_path: str, mods: list[dict]) -> list[str]:
    data = read_json(settings_path) or {}
    entries = (data.get("mod_settings") or {}).get("mod_list") or []
    known = {(m["id"].casefold(), m["source"]) for m in mods}
    order = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        mod_id, source = entry.get("id"), entry.get("source")
        if not isinstance(mod_id, str) or not isinstance(source, str):
            continue
        if (mod_id.casefold(), source) in known:
            raw = f"{mod_id}||{source}"
            if raw not in order:
                order.append(raw)
    for mod in mods:
        raw = mod_key(mod)
        if raw not in order:
            order.append(raw)
    return order


def default_config(mods: list[dict], current_enabled: set[str], initial_order: list[str] | None = None) -> dict:
    ids = {m["id"] for m in mods}

    def pick(hints):
        return sorted(i for i in ids if any(h.casefold() in i.casefold() for h in hints))

    cosmetics = pick(COSMETIC_HINTS)
    multiplayer = [i for i in pick(MULTIPLAYER_HINTS) if i not in cosmetics]
    local = [i for i in ids if i not in cosmetics and i not in multiplayer]
    groups = {
        "皮肤外观": sorted(cosmetics),
        "影响联机（需同步）": sorted(multiplayer),
        "本地工具与内容": sorted(local),
    }
    advisor_core = sorted(
        i for i in local
        if any(h.casefold() in i.casefold() for h in (
            "SpireAdvisor", "BaseLib", "JmcModLib", "LoadOrderManager", "QuickRestart"
        ))
    )
    presets = {
        "纯原版": {"enabled": [], "note": "全部关闭，适合刷 Steam 成就"},
        "顾问（纯净）": {"enabled": advisor_core, "note": "只开 SpireAdvisor 及其依赖/辅助工具"},
        "本地工具全开": {"enabled": sorted(local), "note": "全部不影响联机的工具与单机内容"},
        "皮肤外观全开": {"enabled": sorted(cosmetics), "note": "全部外观类 Mod"},
        "影响联机全套": {"enabled": sorted(multiplayer), "note": "会改变对局、联机时需全员同步"},
        "当前已启用": {"enabled": sorted(current_enabled), "note": "首次运行时从 settings.save 读取"},
    }
    return {
        "version": 2,
        "groups": groups,
        "presets": presets,
        "last_selected": sorted(current_enabled),
        "order": list(initial_order or [mod_key(m) for m in mods]),
        "translate_enabled": False,
        "translations": {},
    }


def load_config(mods: list[dict], current_enabled: set[str], settings_path: str | None = None) -> dict:
    data = read_json(CONFIG_PATH)
    if not isinstance(data, dict) or "groups" not in data or "presets" not in data:
        initial_order = config_order_from_settings(settings_path, mods) if settings_path else None
        data = default_config(mods, current_enabled, initial_order)
        save_config(data)
    data.setdefault("groups", {})
    data.setdefault("presets", {})
    data.setdefault("last_selected", [])
    data.setdefault("order", config_order_from_settings(settings_path, mods) if settings_path else [mod_key(m) for m in mods])
    data.setdefault("translate_enabled", False)
    data.setdefault("translations", {})
    data.setdefault("aliases", {})
    data.setdefault("notes", {})
    data.setdefault("auto_update_notices", True)
    data.setdefault("acknowledged_workshop_updates", {})
    return data


def write_json(path: str, data: dict) -> None:
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=os.path.dirname(path), prefix=".sts2launcher-", suffix=".tmp",
            encoding="utf-8", newline="\n", delete=False,
        ) as handle:
            temp = handle.name
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temp, path)
    finally:
        if temp is not None and os.path.exists(temp):
            os.unlink(temp)


def configure_storage() -> None:
    global CONFIG_PATH, BACKUP_DIR
    try:
        for directory in (HERE, os.path.join(HERE, "backups")):
            if os.path.isdir(directory):
                with tempfile.TemporaryFile(dir=directory):
                    pass
        portable_config = os.path.join(HERE, "launcher_config.json")
        if os.path.exists(portable_config) and not os.access(portable_config, os.W_OK):
            raise PermissionError(portable_config)
        directory = HERE
    except OSError:
        user_data = os.environ.get("APPDATA") or os.path.expanduser("~")
        directory = os.path.join(user_data, "STS2ModLauncher")
        os.makedirs(directory, exist_ok=True)
    CONFIG_PATH = os.path.join(directory, "launcher_config.json")
    BACKUP_DIR = os.path.join(directory, "backups")


def save_config(data: dict) -> None:
    write_json(CONFIG_PATH, data)


class MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("bounds", wintypes.RECT), ("work", wintypes.RECT),
        ("flags", wintypes.DWORD), ("name", ctypes.c_wchar * 32),
    ]


class DisplayDevice(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("name", ctypes.c_wchar * 32), ("description", ctypes.c_wchar * 128),
        ("flags", wintypes.DWORD), ("identity", ctypes.c_wchar * 128), ("key", ctypes.c_wchar * 128),
    ]


def connected_displays() -> list[tuple[str, str]]:
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM,
    )
    monitor_info = USER32.GetMonitorInfoW
    monitor_info.argtypes = (wintypes.HANDLE, ctypes.POINTER(MonitorInfo))
    monitor_info.restype = wintypes.BOOL
    device_info = USER32.EnumDisplayDevicesW
    device_info.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DisplayDevice), wintypes.DWORD)
    device_info.restype = wintypes.BOOL
    enumerate_monitors = USER32.EnumDisplayMonitors
    enumerate_monitors.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT), callback_type, wintypes.LPARAM)
    enumerate_monitors.restype = wintypes.BOOL
    dpi_context = USER32.SetThreadDpiAwarenessContext
    dpi_context.argtypes = (ctypes.c_void_p,)
    dpi_context.restype = ctypes.c_void_p
    displays = []

    @callback_type
    def collect(handle, _dc, _rect, _state):
        monitor = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if monitor_info(handle, ctypes.byref(monitor)):
            device = DisplayDevice(size=ctypes.sizeof(DisplayDevice))
            device_info(monitor.name, 0, ctypes.byref(device), 1)  # EDD_GET_DEVICE_INTERFACE_NAME
            width = monitor.bounds.right - monitor.bounds.left
            height = monitor.bounds.bottom - monitor.bounds.top
            primary = bool(monitor.flags & 1)
            screen_number = monitor.name.rsplit("DISPLAY", 1)[-1]
            role = "主屏" if primary else "副屏"
            label = f"显示器 {screen_number} · {role} · {width}×{height}"
            displays.append((not primary, label, device.identity or monitor.name))
        return True

    previous = dpi_context(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    try:
        if not enumerate_monitors(None, None, collect, 0):
            raise OSError("无法获取当前连接的显示器。")
    finally:
        if previous:
            dpi_context(previous)
    return [(identity, label) for _secondary, label, identity in sorted(displays)]


# ----------------------------------------------------------------------- GUI
class LauncherApp:
    def __init__(self, root: tk.Tk, steam_command: list[str] | None = None, from_game: bool = False):
        self.root = root
        self.steam_command = steam_command
        self.from_game = from_game
        self.root.title(APP_NAME)
        self.root.geometry("1120x740")
        self.root.minsize(960, 620)

        self.game_dir = os.path.dirname(steam_command[0]) if steam_command else detect_game_dir()
        self.steamapps = steamapps_from_game_dir(self.game_dir)
        self.settings_path = find_settings_file()
        self.mods = scan_mods(self.game_dir, self.steamapps)
        current = enabled_ids_from_settings(self.settings_path)
        self.config = load_config(self.mods, current, self.settings_path)
        self.selected = {i for i in self.config.get("last_selected", []) if any(m["id"] == i for m in self.mods)}
        valid_keys = {mod_key(m) for m in self.mods}
        self.order = [raw for raw in self.config.get("order", []) if raw in valid_keys]
        for mod in self.mods:
            raw = mod_key(mod)
            if raw not in self.order:
                self.order.append(raw)
        self.config["order"] = list(self.order)
        save_config(self.config)
        self.current_group: str | None = None
        self.item_by_iid: dict[str, dict] = {}
        self.key_by_iid: dict[str, str] = {}
        self.iid_by_key: dict[tuple[str, str], str] = {}
        self.translate_var = tk.BooleanVar(value=bool(self.config.get("translate_enabled", False)))
        self.notice_var = tk.BooleanVar(value=self.config["auto_update_notices"])
        self.starting = False
        self.handoff_token = None
        self.checking_updates = False
        self.downloading = False

        self._build_ui()
        self._refresh_groups()
        self._refresh_tree()
        self._update_status()
        if self.notice_var.get():
            self.root.after(200, lambda: self._check_updates(automatic=True))

    # -------------------------------------------------------------- UI build
    def _build_ui(self) -> None:
        style = ttk.Style()
        style.configure("Treeview", rowheight=24)

        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="预设：").pack(side="left")
        self.preset_var = tk.StringVar()
        self.preset_combo = ttk.Combobox(top, textvariable=self.preset_var, state="readonly", width=22)
        self.preset_combo.pack(side="left", padx=(0, 6))
        for text, command in (
            ("应用预设", self._apply_preset),
            ("保存当前为预设", self._save_preset),
            ("新建预设", self._new_preset),
            ("删除预设", self._delete_preset),
        ):
            ttk.Button(top, text=text, command=command).pack(side="left", padx=2)
        ttk.Checkbutton(
            top, text="自动翻译名称", variable=self.translate_var, command=self._toggle_translation
        ).pack(side="left", padx=(10, 2))
        ttk.Button(top, text="改译名", command=self._edit_translation).pack(side="left", padx=2)

        sharing = ttk.Frame(self.root, padding=(10, 0, 10, 4))
        sharing.pack(fill="x")
        for text, command in (
            ("复制预设分享码", self._copy_preset_code),
            ("导入分享码", self._import_preset_code),
            ("启动变更日志", self._show_launch_changes),
            ("检查更新", self._check_updates),
            ("Steam 启动入口", self._show_steam_entry),
            ("游戏显示器", self._show_display_settings),
        ):
            ttk.Button(sharing, text=text, command=command).pack(side="left", padx=(0, 4))
        ttk.Checkbutton(
            sharing, text="自动提醒更新", variable=self.notice_var, command=self._set_auto_notices,
        ).pack(side="left", padx=(10, 0))

        main = ttk.PanedWindow(self.root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=10, pady=6)

        left = ttk.Frame(main, width=250)
        left.pack_propagate(False)
        main.add(left, weight=0)
        ttk.Label(left, text="分组（点击筛选）").pack(anchor="w", pady=(0, 4))
        self.group_list = tk.Listbox(left, height=10, activestyle="none", exportselection=False)
        self.group_list.pack(fill="both", expand=True)
        self.group_list.bind("<<ListboxSelect>>", self._on_group_select)
        group_btns = ttk.Frame(left)
        group_btns.pack(fill="x", pady=4)
        for row, col, text, command in (
            (0, 0, "新建分组", self._new_group),
            (0, 1, "重命名", self._rename_group),
            (1, 0, "删除分组", self._delete_group),
            (1, 1, "全选本组", self._select_group),
            (2, 0, "取消本组", self._deselect_group),
            (2, 1, "加入分组", self._add_to_group),
            (3, 0, "移出分组", self._remove_from_group),
            (3, 1, "刷新", self._reload_all),
        ):
            ttk.Button(group_btns, text=text, command=command).grid(row=row, column=col, sticky="ew", padx=2, pady=2)
        group_btns.columnconfigure(0, weight=1)
        group_btns.columnconfigure(1, weight=1)

        order_box = ttk.LabelFrame(left, text="加载顺序（选中 Mod 后生效）", padding=4)
        order_box.pack(fill="x", pady=(6, 0))
        for row, col, text, command in (
            (0, 0, "↑ 上移", lambda: self._move_selected(-1)),
            (0, 1, "↓ 下移", lambda: self._move_selected(1)),
            (1, 0, "⇈ 置顶", lambda: self._move_selected("top")),
            (1, 1, "⇊ 置底", lambda: self._move_selected("bottom")),
            (2, 0, "依赖排序", self._smart_sort),
            (2, 1, "恢复游戏顺序", self._reset_order),
        ):
            ttk.Button(order_box, text=text, command=command).grid(row=row, column=col, sticky="ew", padx=2, pady=2)
        order_box.columnconfigure(0, weight=1)
        order_box.columnconfigure(1, weight=1)

        right = ttk.Frame(main)
        main.add(right, weight=1)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        table = ttk.Frame(right)
        table.grid(row=0, column=0, sticky="nsew")
        columns = ("sel", "name", "modid", "source", "groups", "type", "note")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", selectmode="extended")
        headings = {
            "sel": ("选", 38), "name": ("名称", 174), "modid": ("ID", 170),
            "source": ("来源", 55), "groups": ("分组", 125), "type": ("玩法", 45),
            "note": ("备注", 110),
        }
        for col, (text, width) in headings.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, minwidth=35, anchor="w", stretch=col in {"name", "modid", "groups", "note"})
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<<TreeviewSelect>>", self._refresh_detail)

        detail = ttk.LabelFrame(right, text="Mod 详情", padding=4)
        detail.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.detail_text = ScrolledText(detail, height=4, wrap="word", state="disabled")
        self.detail_text.pack(fill="x")
        ttk.Button(detail, text="编辑别名 / 备注", command=self._edit_annotation).pack(anchor="e", pady=(4, 0))

        bottom = ttk.Frame(self.root, padding=(10, 6))
        bottom.pack(fill="x")
        self.status = ttk.Label(bottom, foreground="#444444")
        self.status.pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="全选", command=self._select_all).pack(side="right", padx=3)
        ttk.Button(bottom, text="全不选", command=self._deselect_all).pack(side="right", padx=3)
        ttk.Button(bottom, text="启动原版", command=self._launch_vanilla).pack(side="right", padx=8)
        ttk.Button(bottom, text="启动 Mod 版", command=self._launch_modded).pack(side="right", padx=3)

        self._refresh_presets()

    # ------------------------------------------------------------- rendering
    def _mod_groups(self, mod_id: str) -> list[str]:
        return [name for name, ids in self.config["groups"].items() if mod_id in ids]

    def _visible_mods(self) -> list[dict]:
        by_key = {(m["id"].casefold(), m["source"]): m for m in self.mods}
        ordered = []
        for raw in self.order:
            key = key_parts(raw)
            mod = by_key.get(key)
            if mod is not None:
                ordered.append(mod)
        known = {mod_key(m) for m in ordered}
        ordered.extend(m for m in self.mods if mod_key(m) not in known)
        if self.current_group is None:
            return ordered
        ids = set(self.config["groups"].get(self.current_group, []))
        return [m for m in ordered if m["id"] in ids]

    def _refresh_groups(self) -> None:
        self.group_list.delete(0, "end")
        self.group_list.insert("end", "全部 Mod")
        for name in self.config["groups"]:
            self.group_list.insert("end", name)
        self.group_list.selection_clear(0, "end")
        self.group_list.selection_set(0)

    def _refresh_presets(self) -> None:
        self.preset_combo["values"] = list(self.config["presets"].keys())
        if self.config["presets"]:
            self.preset_var.set(next(iter(self.config["presets"])))

    def _refresh_tree(self) -> None:
        selection = set(self._selected_keys())
        self.tree.delete(*self.tree.get_children())
        self.item_by_iid.clear()
        self.key_by_iid.clear()
        self.iid_by_key.clear()
        for index, mod in enumerate(self._visible_mods()):
            key = (mod["id"].casefold(), mod["source"])
            raw = mod_key(mod)
            iid = f"row{index}"
            values = (
                "☑" if mod["id"] in self.selected else "☐",
                translated_name(mod, self.config), mod["id"],
                "工坊" if mod["source"] == "steam_workshop" else "本地",
                "、".join(self._mod_groups(mod["id"])),
                "是" if mod["affects_gameplay"] else "",
                self.config["notes"].get(raw, "").replace("\n", " "),
            )
            self.tree.insert("", "end", iid=iid, values=values)
            self.item_by_iid[iid] = mod
            self.key_by_iid[iid] = raw
            self.iid_by_key[key] = iid
            if raw in selection:
                self.tree.selection_add(iid)
        self._update_status()
        self._refresh_detail()

    def _focused_mod(self) -> dict | None:
        selection = self.tree.selection()
        return self.item_by_iid.get(selection[0]) if selection else None

    def _refresh_detail(self, _event=None) -> None:
        mod = self._focused_mod()
        if mod is None:
            text = "选择一行查看说明、前置和备注。"
        else:
            version = f" · {mod['version']}" if mod["version"] else ""
            text = f"{mod['name']}{version}\n{mod['description'] or '此 Mod 的 manifest 没有说明。'}"
            if mod["deps"]:
                text += "\n前置：" + "、".join(mod["deps"])
            note = self.config["notes"].get(mod_key(mod))
            if note:
                text += "\n备注：" + note
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", text)
        self.detail_text.configure(state="disabled")

    def _edit_annotation(self) -> None:
        mod = self._focused_mod()
        if mod is None:
            messagebox.showinfo(APP_NAME, "请先选中一个 Mod。", parent=self.root)
            return
        key = mod_key(mod)
        alias = simpledialog.askstring(
            APP_NAME, f"{mod['id']} 的别名（留空清除）：",
            initialvalue=self.config["aliases"].get(key, ""), parent=self.root,
        )
        if alias is None:
            return
        note = simpledialog.askstring(
            APP_NAME, f"{mod['id']} 的备注（留空清除）：",
            initialvalue=self.config["notes"].get(key, ""), parent=self.root,
        )
        if note is None:
            return
        for field, value in (("aliases", alias), ("notes", note)):
            if value.strip():
                self.config[field][key] = value.strip()
            else:
                self.config[field].pop(key, None)
        self._save_cfg()
        self._refresh_tree()

    def _update_status(self) -> None:
        total = len(self.mods)
        on = len({m["id"] for m in self.mods if m["id"] in self.selected})
        setting_name = os.path.basename(self.settings_path)
        self.status.configure(
            text=f"共 {total} 个 Mod，已选 {on} 个  |  设置文件：{setting_name}  |  启动前自动备份 settings.save"
        )

    # -------------------------------------------------------------- handlers
    def _on_group_select(self, _event=None) -> None:
        sel = self.group_list.curselection()
        if not sel:
            return
        value = self.group_list.get(sel[0])
        self.current_group = None if value == "全部 Mod" else value
        self._refresh_tree()

    def _on_tree_click(self, event) -> str:
        column = self.tree.identify_column(event.x)
        if column != "#1":
            return ""
        iid = self.tree.identify_row(event.y)
        mod = self.item_by_iid.get(iid)
        if not mod:
            return ""
        self._toggle(mod["id"])
        return "break"

    def _toggle(self, mod_id: str) -> None:
        if mod_id in self.selected:
            self.selected.discard(mod_id)
        else:
            self.selected.add(mod_id)
        self._refresh_tree()

    def _selected_mod_ids(self) -> list[str]:
        ids = []
        for iid in self.tree.selection():
            mod = self.item_by_iid.get(iid)
            if mod and mod["id"] not in ids:
                ids.append(mod["id"])
        return ids

    # ------------------------------------------------------- order / translate
    def _selected_keys(self) -> list[str]:
        keys = []
        for iid in self.tree.selection():
            raw = self.key_by_iid.get(iid)
            if raw and raw not in keys:
                keys.append(raw)
        return keys

    def _toggle_translation(self) -> None:
        self.config["translate_enabled"] = bool(self.translate_var.get())
        self._save_cfg()
        self._refresh_tree()

    def _edit_translation(self) -> None:
        ids = self._selected_mod_ids()
        if not ids:
            messagebox.showinfo(APP_NAME, "请先在右侧选中一个 Mod")
            return
        mod = next((m for m in self.mods if m["id"] == ids[0]), None)
        if not mod:
            return
        current = translated_name(mod, self.config)
        value = simpledialog.askstring(
            APP_NAME, f"「{mod['id']}」的显示名称：", initialvalue=current, parent=self.root
        )
        if value is None:
            return
        translations = self.config.setdefault("translations", {})
        if not value.strip() or value.strip() == mod["name"]:
            translations.pop(mod["id"], None)
        else:
            translations[mod["id"]] = value.strip()
        self._save_cfg()
        self._refresh_tree()

    def _move_selected(self, where) -> None:
        keys = set(self._selected_keys())
        if not keys:
            messagebox.showinfo(APP_NAME, "请先在右侧选中要调整顺序的 Mod")
            return
        visible = [mod_key(m) for m in self._visible_mods()]
        moved = [key for key in visible if key in keys]
        rest = [key for key in visible if key not in keys]
        if where == -1:
            insert_at = max(0, visible.index(moved[0]) - 1)
        elif where == 1:
            insert_at = min(len(rest), visible.index(moved[-1]) + 1)
        elif where == "top":
            insert_at = 0
        else:
            insert_at = len(rest)
        new_visible = rest[:insert_at] + moved + rest[insert_at:]
        visible_set = set(visible)
        iterator = iter(new_visible)
        self.order = [raw if raw not in visible_set else next(iterator) for raw in self.order]
        self._save_cfg()
        self._refresh_tree()

    def _smart_sort(self) -> None:
        by_key = {(m["id"].casefold(), m["source"]): m for m in self.mods}
        all_ids = {m["id"].casefold() for m in self.mods}
        remaining = list(self.order)
        result: list[str] = []
        placed: set[str] = set()
        while remaining:
            progressed = False
            for raw in list(remaining):
                mod = by_key.get(key_parts(raw))
                if mod is None:
                    remaining.remove(raw)
                    continue
                deps = {dep.casefold() for dep in mod.get("deps", [])}
                if all(dep in placed or dep not in all_ids for dep in deps):
                    result.append(raw)
                    placed.add(mod["id"].casefold())
                    remaining.remove(raw)
                    progressed = True
            if not progressed:
                result.extend(remaining)
                break
        self.order = result
        self._save_cfg()
        self._refresh_tree()

    def _reset_order(self) -> None:
        if messagebox.askyesno(APP_NAME, "恢复为游戏 settings.save 当前的加载顺序？"):
            self.order = config_order_from_settings(self.settings_path, self.mods)
            self._save_cfg()
            self._refresh_tree()

    def _current_group_name(self) -> str | None:
        if self.current_group is None:
            messagebox.showinfo(APP_NAME, "请先选择一个分组（不要选“全部 Mod”）")
            return None
        return self.current_group

    # ---------------------------------------------------------------- groups
    def _save_cfg(self) -> None:
        self.config["last_selected"] = sorted(self.selected)
        self.config["order"] = list(self.order)
        self.config["translate_enabled"] = bool(self.translate_var.get()) if hasattr(self, "translate_var") else bool(self.config.get("translate_enabled", False))
        save_config(self.config)

    def _new_group(self) -> None:
        name = simpledialog.askstring(APP_NAME, "新分组名称：", parent=self.root)
        if name and name.strip():
            name = name.strip()
            self.config["groups"].setdefault(name, [])
            self._save_cfg()
            self._refresh_groups()
            self._refresh_tree()

    def _rename_group(self) -> None:
        name = self._current_group_name()
        if not name:
            return
        new_name = simpledialog.askstring(APP_NAME, "重命名为：", initialvalue=name, parent=self.root)
        if new_name and new_name.strip() and new_name.strip() != name:
            new_name = new_name.strip()
            self.config["groups"][new_name] = self.config["groups"].pop(name)
            self.current_group = new_name
            self._save_cfg()
            self._refresh_groups()
            self._refresh_tree()

    def _delete_group(self) -> None:
        name = self._current_group_name()
        if not name:
            return
        if messagebox.askyesno(APP_NAME, f"删除分组「{name}」？（不会删除 Mod 本身）"):
            self.config["groups"].pop(name, None)
            self.current_group = None
            self._save_cfg()
            self._refresh_groups()
            self._refresh_tree()

    def _group_ids(self) -> set[str]:
        if not self.current_group:
            return set()
        return set(self.config["groups"].get(self.current_group, []))

    def _select_group(self) -> None:
        ids = self._group_ids()
        self.selected.update(ids & {m["id"] for m in self.mods})
        self._save_cfg()
        self._refresh_tree()

    def _deselect_group(self) -> None:
        self.selected.difference_update(self._group_ids())
        self._save_cfg()
        self._refresh_tree()

    def _add_to_group(self) -> None:
        name = self._current_group_name()
        if not name:
            return
        ids = self._selected_mod_ids()
        if not ids:
            messagebox.showinfo(APP_NAME, "请先在右侧列表选中一个或多个 Mod")
            return
        group = self.config["groups"].setdefault(name, [])
        for mod_id in ids:
            if mod_id not in group:
                group.append(mod_id)
        self._save_cfg()
        self._refresh_tree()

    def _remove_from_group(self) -> None:
        name = self._current_group_name()
        if not name:
            return
        ids = set(self._selected_mod_ids())
        group = self.config["groups"].get(name, [])
        self.config["groups"][name] = [i for i in group if i not in ids]
        self._save_cfg()
        self._refresh_tree()

    # --------------------------------------------------------------- presets
    def _selected_order(self) -> list[str]:
        return [key for key in self.order if key.split("||", 1)[0] in self.selected]

    def _copy_preset_code(self) -> None:
        name = simpledialog.askstring(APP_NAME, "分享预设的名称：", initialvalue="共享预设", parent=self.root)
        if name is None:
            return
        name = name.strip()
        if not 0 < len(name) <= 80:
            messagebox.showerror(APP_NAME, "名称需要 1–80 个字符。", parent=self.root)
            return
        order = self._selected_order()
        try:
            code = encode_preset(name, order, preset_workshop_items(self.mods, order))
        except ValueError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        messagebox.showinfo(APP_NAME, f"已复制「{name}」的分享码（{len(order)} 条）。", parent=self.root)

    def _import_preset_code(self) -> None:
        code = simpledialog.askstring(APP_NAME, "粘贴 STS2P1 分享码：", parent=self.root)
        if code is None:
            return
        try:
            name, order, workshop = decode_preset(code)
        except ValueError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        presets = self.config["presets"]
        unique_name = name
        suffix = 2
        while unique_name in presets:
            unique_name = f"{name} ({suffix})"
            suffix += 1
        presets[unique_name] = {
            "enabled": [key.split("||", 1)[0] for key in order],
            "order": order, "workshop": workshop, "note": "",
        }
        self._refresh_presets()
        self.preset_var.set(unique_name)
        self._apply_preset()

    def _apply_preset(self) -> None:
        name = self.preset_var.get()
        preset = self.config["presets"].get(name)
        if not preset:
            return
        missing = []
        if "order" in preset:
            matched, missing = match_shared_order(preset["order"], self.mods)
            self.selected = {key.split("||", 1)[0] for key in matched}
            matched_keys = set(matched)
            self.order = matched + [key for key in self.order if key not in matched_keys]
        else:
            available = {m["id"] for m in self.mods}
            self.selected = set(preset.get("enabled", [])) & available
        self._save_cfg()
        self._refresh_tree()
        if missing:
            self._show_missing_mods(name, preset.get("workshop", {}), missing)
        else:
            messagebox.showinfo(APP_NAME, f"已应用预设「{name}」。点「启动 Mod 版」才会写入游戏设置。", parent=self.root)

    def _save_preset(self, name: str | None = None, overwrite: bool = True) -> None:
        if name is None:
            name = self.preset_var.get()
        if not name:
            self._new_preset()
            return
        if name in self.config["presets"] and not overwrite:
            messagebox.showinfo(APP_NAME, "预设名已存在，请换一个名字")
            return
        order = self._selected_order()
        self.config["presets"][name] = {
            "enabled": sorted(self.selected), "order": order,
            "workshop": preset_workshop_items(self.mods, order), "note": "",
        }
        self._save_cfg()
        self._refresh_presets()
        self.preset_var.set(name)

    def _new_preset(self) -> None:
        name = simpledialog.askstring(APP_NAME, "预设名称（保存当前勾选状态）：", parent=self.root)
        if name and name.strip():
            self._save_preset(name.strip(), overwrite=False)

    def _delete_preset(self) -> None:
        name = self.preset_var.get()
        if name in self.config["presets"] and messagebox.askyesno(APP_NAME, f"删除预设「{name}」？"):
            self.config["presets"].pop(name, None)
            self._save_cfg()
            self._refresh_presets()

    # --------------------------------------------------------------- actions
    def _select_all(self) -> None:
        self.selected = {m["id"] for m in self.mods}
        self._save_cfg()
        self._refresh_tree()

    def _deselect_all(self) -> None:
        self.selected.clear()
        self._save_cfg()
        self._refresh_tree()

    def _reload_all(self) -> None:
        self.mods = scan_mods(self.game_dir, self.steamapps)
        self.selected = {i for i in self.config.get("last_selected", []) if any(m["id"] == i for m in self.mods)}
        valid = {mod_key(m) for m in self.mods}
        self.order = [raw for raw in self.order if raw in valid]
        for mod in self.mods:
            raw = mod_key(mod)
            if raw not in self.order:
                self.order.append(raw)
        self._save_cfg()
        self._refresh_groups()
        self._refresh_tree()

    def _show_steam_entry(self) -> None:
        exe = os.path.join(HERE, "STS2ModLauncher.exe")
        if not os.path.isfile(exe):
            messagebox.showinfo(APP_NAME, "请用包含 EXE 的工坊包设置 Steam 启动入口。", parent=self.root)
            return
        option = f'"{exe}" --steam-entry %command%'
        dialog = tk.Toplevel(self.root)
        dialog.title("Steam 启动入口")
        dialog.transient(self.root)
        ttk.Label(dialog, text="在 Steam 库打开游戏的「属性 → 通用」，把下方内容粘贴到「启动选项」。",
                  wraplength=580).pack(anchor="w", padx=12, pady=(12, 6))
        entry = ttk.Entry(dialog, width=80)
        entry.insert(0, option)
        entry.state(["readonly"])
        entry.pack(fill="x", padx=12)
        status = tk.StringVar(dialog)

        def copy_option():
            self.root.clipboard_clear()
            self.root.clipboard_append(option)
            status.set("启动选项已复制。")

        buttons = ttk.Frame(dialog, padding=10)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="复制启动选项", command=copy_option).pack(side="left")
        ttk.Label(buttons, textvariable=status).pack(side="left", padx=8)
        ttk.Button(buttons, text="关闭", command=dialog.destroy).pack(side="right")

    def _show_display_settings(self) -> None:
        path = os.path.join(game_profile_root(), DISPLAY_PREF_NAME)
        data = read_json(path)
        saved = data.get("monitor_id", "") if isinstance(data, dict) else ""
        if not isinstance(saved, str):
            saved = ""
        try:
            displays = [("", "跟随游戏设置"), *connected_displays()]
        except OSError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return

        saved_index = next((i for i, (identity, _) in enumerate(displays) if identity.casefold() == saved.casefold()), None)
        if saved_index is None:
            saved_index = len(displays)
            displays.append((saved, "已选显示器未连接，下次使用主屏"))

        dialog = tk.Toplevel(self.root)
        dialog.title("游戏显示器")
        dialog.transient(self.root)
        dialog.grab_set()
        content = ttk.Frame(dialog, padding=14)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="伴随 Mod 启用时，下次进入游戏会将窗口放到所选显示器。"
                  "如果显示器断开，会临时使用主屏。", wraplength=410).pack(anchor="w")
        picker = ttk.Combobox(content, state="readonly", values=[label for _, label in displays], width=42)
        picker.current(saved_index)
        picker.pack(fill="x", pady=10)

        def save():
            try:
                write_json(path, {"monitor_id": displays[picker.current()][0]})
            except OSError as exc:
                messagebox.showerror(APP_NAME, f"保存显示器设置失败。\n{exc}", parent=dialog)
                return
            dialog.destroy()

        ttk.Button(content, text="保存", command=save).pack(side="right")
        ttk.Button(content, text="取消", command=dialog.destroy).pack(side="right", padx=6)

    def _background(self, task, done, timeout: float = 20.0) -> None:
        output = queue.SimpleQueue()
        deadline = time.monotonic() + timeout

        def worker():
            try:
                output.put((task(), None))
            except Exception as exc:
                output.put((None, str(exc)))

        def poll():
            try:
                value, error = output.get_nowait()
            except queue.Empty:
                if time.monotonic() < deadline:
                    self.root.after(100, poll)
                    return
                value, error = None, "Steam 暂未响应。可以稍后刷新或重试。"
            done(value, error)

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, poll)

    def _download_workshop(self, items: list[int], subscribe: bool, done) -> None:
        if self.downloading or not items:
            return
        self.downloading = True

        def work():
            with SteamWorkshop(self.game_dir) as workshop:
                return workshop.download(list(dict.fromkeys(items)), subscribe)

        def complete(results, error):
            self.downloading = False
            done(results or {}, error)

        self._background(work, complete)

    def _show_missing_mods(self, name: str, workshop: dict, missing: list[str]) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title(f"预设缺少 {len(missing)} 个 Mod")
        dialog.transient(self.root)
        dialog.grab_set()
        ttk.Label(dialog, text="已应用本机已有的 Mod。选择带工坊编号的缺项，让 Steam 订阅并下载。",
                  wraplength=640).pack(anchor="w", padx=10, pady=(10, 4))
        list_frame = ttk.Frame(dialog)
        list_frame.pack(fill="both", expand=True, padx=10)
        table = ttk.Treeview(list_frame, show="headings", columns=("name", "id", "status"), height=10,
                             selectmode="extended")
        for column, title, width in (("name", "缺少的 Mod", 280), ("id", "工坊编号", 105), ("status", "状态", 235)):
            table.heading(column, text=title)
            table.column(column, width=width, minwidth=80)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        available = {}
        for index, key in enumerate(missing):
            entry = workshop.get(key, {})
            item = workshop_id(entry.get("item"))
            row = str(index)
            mod_id = key.split("||", 1)[0]
            title = entry.get("title") or mod_id
            status = "可从 Steam 工坊下载" if item else "需要原 Mod 包或带编号的分享码"
            table.insert("", "end", iid=row, values=(title, item or "", status))
            if item is not None:
                available[row] = item
        status = tk.StringVar(dialog, "按住 Ctrl 可多选。Steam 下载完成后可重新扫描并应用预设。")
        ttk.Label(dialog, textvariable=status, wraplength=610).pack(anchor="w", padx=10, pady=5)
        controls = ttk.Frame(dialog, padding=(10, 0, 10, 10))
        controls.pack(fill="x")

        def dispatch(all_items: bool):
            rows = list(available) if all_items else [row for row in table.selection() if row in available]
            if not rows:
                status.set("请选中可下载的 Mod。按住 Ctrl 可多选。")
                return
            status.set("正在校验工坊条目并联系 Steam…")
            download_selected.state(["disabled"])
            download_all.state(["disabled"])
            refresh.state(["disabled"])

            def complete(results, error):
                if not dialog.winfo_exists():
                    return
                status.set(error or "请求已处理。Steam 下载完成后可重新扫描。")
                for row in rows:
                    item = available[row]
                    table.set(row, "status", results.get(item, (False, "未提交"))[1])
                for button in (download_selected, download_all, refresh):
                    button.state(["!disabled"])

            self._download_workshop([available[row] for row in rows], True, complete)

        def reapply():
            dialog.destroy()
            self._reload_all()
            self.preset_var.set(name)
            self._apply_preset()

        download_all = ttk.Button(controls, text="下载全部工坊缺项", command=lambda: dispatch(True))
        download_selected = ttk.Button(controls, text="下载所选", command=lambda: dispatch(False))
        refresh = ttk.Button(controls, text="重新扫描并应用", command=reapply)
        for button in (download_all, download_selected, refresh):
            button.pack(side="left", padx=(0, 4))
        if not available or self.downloading:
            download_all.state(["disabled"])
            download_selected.state(["disabled"])
        ttk.Button(controls, text="关闭", command=dialog.destroy).pack(side="right")

    def _set_auto_notices(self) -> None:
        self.config["auto_update_notices"] = bool(self.notice_var.get())
        save_config(self.config)

    def _check_updates(self, automatic: bool = False) -> None:
        if self.checking_updates or (automatic and not self.notice_var.get()):
            return
        self.checking_updates = True

        def scan():
            mods = scan_mods(self.game_dir, self.steamapps)
            return mods, mod_snapshot(mods), workshop_cache(self.steamapps)

        def scanned(result, error):
            if error:
                self.checking_updates = False
                if not automatic:
                    messagebox.showinfo(APP_NAME, error, parent=self.root)
                return
            mods, current, cache = result
            items = list({mod["workshop_id"] for mod in mods if mod.get("workshop_id")})

            def get_steam_states():
                with SteamWorkshop(self.game_dir) as workshop:
                    return workshop.states(items)

            if items:
                self._background(get_steam_states, lambda states, _: complete(mods, current, cache, states or {}),
                                 timeout=4.0)
            else:
                complete(mods, current, cache, {})

        def complete(mods, current, cache, states):
            self.checking_updates = False
            first_check = "noticed_mods" not in self.config
            before = self.config.setdefault("noticed_mods", dict(self.config.get("last_launch_mods") or current))
            acknowledged = self.config["acknowledged_workshop_updates"]
            old_before, old_acknowledged = dict(before), dict(acknowledged)
            for key, value in current.items():
                before.setdefault(key, value)
            for mod in mods:
                item = mod.get("workshop_id")
                installed, latest = cache.get(item, ("", ""))
                if (item and installed and latest == installed and acknowledged.get(str(item)) == installed
                        and not states.get(item, 0) & ITEM_NEEDS_UPDATE):
                    key = mod_key(mod)
                    if key in current:
                        before[key] = current[key]
                    acknowledged.pop(str(item))
            if first_check or old_before != before or old_acknowledged != acknowledged:
                save_config(self.config)
            notices = update_notices(mods, current, before, states, cache, acknowledged)
            if automatic and (self.starting or self.root.grab_current() is not None):
                return
            if notices and (not automatic or self.notice_var.get()):
                self._show_update_notices(notices)
            elif not automatic:
                messagebox.showinfo(APP_NAME, "没有新的 Mod 更新提醒。", parent=self.root)

        self._background(scan, scanned)

    def _ack_updates(self, notices: list[dict]) -> None:
        before = self.config["noticed_mods"]
        acknowledged = self.config["acknowledged_workshop_updates"]
        for notice in notices:
            if notice["local"] is not None:
                before[notice["key"]] = notice["local"]
            if notice["item"] is not None:
                acknowledged[str(notice["item"])] = notice["token"]
        save_config(self.config)

    def _show_update_notices(self, notices: list[dict]) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title(f"发现 {len(notices)} 个 Mod 更新")
        dialog.transient(self.root)
        dialog.grab_set()
        log = ScrolledText(dialog, width=72, height=min(14, max(4, len(notices) + 1)), wrap="word")
        log.pack(fill="both", expand=True, padx=10, pady=10)
        log.insert("1.0", "\n".join(f"{n['name']} · {n['status']}" for n in notices))
        log.configure(state="disabled")
        status = tk.StringVar(dialog, "已下载的更新会在下次进游戏时生效。")
        ttk.Label(dialog, textvariable=status, wraplength=610).pack(anchor="w", padx=10, pady=(0, 5))
        controls = ttk.Frame(dialog, padding=(10, 0, 10, 10))
        controls.pack(fill="x")
        actionable = [notice["item"] for notice in notices if notice["item"] is not None]

        def acknowledge():
            self._ack_updates(notices)
            dialog.destroy()

        def turn_off():
            self.notice_var.set(False)
            self._set_auto_notices()
            dialog.destroy()

        def update():
            for button in buttons:
                button.state(["disabled"])
            status.set("正在联系 Steam…")

            def complete(results, error):
                reviewed = [n for n in notices if n["item"] is None or results.get(n["item"], (False, ""))[0]]
                if reviewed:
                    self._ack_updates(reviewed)
                if not dialog.winfo_exists():
                    return
                for button in buttons:
                    button.state(["!disabled"])
                status.set(error or "\n".join(f"{item} · {text}" for item, (_, text) in results.items()))

            self._download_workshop(actionable, False, complete)

        buttons = []
        for text, command in (
            ("立即更新工坊项", update), ("我知道了", acknowledge),
            ("下次提醒", dialog.destroy), ("关闭自动提醒", turn_off),
        ):
            button = ttk.Button(controls, text=text, command=command)
            button.pack(side="left", padx=(0, 5))
            buttons.append(button)
        if not actionable or self.downloading:
            buttons[0].state(["disabled"])

    def _show_launch_changes(self) -> None:
        baseline = self.config.get("last_launch_mods")
        if baseline is None:
            messagebox.showinfo(APP_NAME, "首次启动 Mod 版后会建立本地对比基准。", parent=self.root)
            return
        current = mod_snapshot(scan_mods(self.game_dir, self.steamapps))
        lines = snapshot_changes(baseline, current) or ["没有检测到本地 Mod 文件变动。"]
        dialog = tk.Toplevel(self.root)
        dialog.title("启动变更日志")
        dialog.transient(self.root)
        log = ScrolledText(dialog, width=72, height=18, wrap="word")
        log.pack(fill="both", expand=True, padx=10, pady=10)
        log.insert("end", f"自上次启动（{self.config.get('last_launch_time', '时间未知')}）以来\n")
        log.insert("end", "\n".join(lines))
        last_changes = self.config.get("last_launch_changes", [])
        if last_changes:
            log.insert("end", "\n\n上次启动时记录的变更\n" + "\n".join(last_changes))
        log.configure(state="disabled")
        ttk.Button(dialog, text="关闭", command=dialog.destroy).pack(pady=(0, 10))

    def _do_launch(self, vanilla: bool) -> None:
        if self.starting:
            return
        enabled = set() if vanilla else set(self.selected)
        try:
            if is_game_running():
                raise RuntimeError("游戏仍在运行，请完全退出后重试。")
            warnings = dependency_warnings(self.mods, enabled)
            if warnings:
                summary = "\n".join(warnings[:12])
                if len(warnings) > 12:
                    summary += f"\n另有 {len(warnings) - 12} 个前置问题。"
                if not messagebox.askokcancel(
                    "前置依赖未满足", f"{summary}\n\n仍要写入并启动吗？",
                    default="cancel", icon="warning", parent=self.root,
                ):
                    return
            if is_game_running():
                raise RuntimeError("游戏仍在运行，请完全退出后重试。")
            backup, on_count, total = apply_settings(
                self.settings_path, self.mods, enabled, vanilla, order=self.order
            )
        except Exception as exc:  # noqa: BLE001 - show any failure to the user
            messagebox.showerror(APP_NAME, f"写入 settings.save 失败：\n{exc}")
            return
        self.config["last_selected"] = sorted(enabled)
        try:
            save_config(self.config)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"游戏设置已写入，但启动器配置保存失败。\n备份：{backup}\n{exc}")
            return
        label = "原版（全部 Mod 关闭）" if vanilla else f"Mod 版（{on_count}/{total} 个启用）"
        if self.from_game and os.environ.get("SteamAppId") == STEAM_APP_ID:
            messagebox.showinfo(APP_NAME, f"已写入 {label}\n备份：{backup}\n"
                                "关闭此窗口后，Steam 会释放之前的游戏。请从 Steam 再点「开始游戏」。",
                                parent=self.root)
            self.root.destroy()
            return
        try:
            if self.steam_command is None:
                self.handoff_token = uuid.uuid4().hex
                write_json(handoff_path(), {
                    "pid": os.getpid(), "time": time.time(), "token": self.handoff_token,
                    "identity": handoff_identity(self.game_dir, self.settings_path),
                })
            process = launch_game(self.game_dir, self.steam_command)
        except Exception as exc:  # noqa: BLE001
            self._clear_handoff()
            messagebox.showerror(APP_NAME, f"游戏设置已写入。启动失败：{exc}\n备份：{backup}", parent=self.root)
            return
        self.starting = True
        self.status.configure(text=f"已写入 {label}。正在等游戏进程启动…")
        started = time.monotonic()
        current = mod_snapshot(self.mods)

        def verify():
            try:
                active = process.poll() is None if process is not None else is_game_running()
            except OSError as exc:
                active = False
                failure = str(exc)
            else:
                failure = ""
            if active:
                self.starting = False
                self._clear_handoff()
                if not vanilla:
                    self._record_launch(current)
                if self.steam_command:
                    self.root.destroy()
                else:
                    self.status.configure(text=f"已启动 {label}。备份：{backup}")
                return
            if not failure and process is None and time.monotonic() - started < 25:
                self.root.after(400, verify)
                return
            self.starting = False
            self._clear_handoff()
            detail = failure or "Steam 尚未拉起游戏，请查看客户端的提示。"
            messagebox.showinfo(APP_NAME, f"游戏设置已写入。{detail}\n备份：{backup}", parent=self.root)
            self._update_status()

        self.root.after(800, verify)

    def _clear_handoff(self) -> None:
        request = read_json(handoff_path())
        if self.handoff_token and isinstance(request, dict) and request.get("token") == self.handoff_token:
            try:
                os.unlink(handoff_path())
            except OSError:
                pass
        self.handoff_token = None

    def _record_launch(self, current: dict) -> None:
        baseline = self.config.get("last_launch_mods")
        self.config["last_launch_changes"] = snapshot_changes(baseline, current) if baseline is not None else []
        self.config["last_launch_mods"] = current
        self.config["last_launch_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            save_config(self.config)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"游戏已启动，但保存变更日志失败。\n{exc}", parent=self.root)

    def _launch_modded(self) -> None:
        self._do_launch(vanilla=False)

    def _launch_vanilla(self) -> None:
        self._do_launch(vanilla=True)


def wait_for_pid_exit(pid: int, timeout: float = 30.0) -> None:
    if not 0 < pid <= 0xFFFFFFFF:
        raise ValueError("进程 ID 无效。")
    handle = KERNEL32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: the PID has already exited
            return
        raise ctypes.WinError(error)
    try:
        result = KERNEL32.WaitForSingleObject(handle, round(timeout * 1000))
        if result == 0x00000102:  # WAIT_TIMEOUT
            raise RuntimeError("等候游戏退出超时。请完全退出游戏，再打开启动器。")
        if result != 0:  # WAIT_OBJECT_0
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        KERNEL32.CloseHandle(handle)


def main() -> int:
    try:
        parser = argparse.ArgumentParser(add_help=False, exit_on_error=False)
        parser.add_argument("--wait-for-pid", type=int)
        arguments = sys.argv[1:]
        steam_command = original_steam_command(arguments)
        launcher_arguments = arguments[:arguments.index("--steam-entry")] if steam_command else arguments
        args, _unknown = parser.parse_known_args(launcher_arguments)
        if args.wait_for_pid is not None:
            wait_for_pid_exit(args.wait_for_pid)
        configure_storage()
        if steam_command:
            game_dir = os.path.dirname(steam_command[0])
            try:
                settings_path = find_settings_file()
            except RuntimeError:
                root = tk.Tk()
                root.withdraw()
                if messagebox.askokcancel(APP_NAME, "游戏还未生成 settings.save。先打开游戏生成设置吗？",
                                          parent=root):
                    launch_game(game_dir, steam_command)
                root.destroy()
                return 0
            if consume_handoff(game_dir, settings_path):
                launch_game(game_dir, steam_command)
                return 0
    except (argparse.ArgumentError, OSError, RuntimeError, ValueError) as exc:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, f"启动器初始化失败：\n{exc}", parent=root)
        root.destroy()
        return 1
    root = tk.Tk()
    try:
        LauncherApp(root, steam_command, from_game=args.wait_for_pid is not None)
    except Exception as exc:  # noqa: BLE001
        messagebox.showerror(APP_NAME, f"启动器初始化失败：\n{exc}")
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
