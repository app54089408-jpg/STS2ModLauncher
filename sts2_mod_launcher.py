# -*- coding: utf-8 -*-
r"""STS2 Mod Launcher - pre-launch mod selector with groups and presets.

Writes the game's real settings.save mod_list before launching, so both
Workshop mods (source=steam_workshop) and manual mods in <game>\mods
(source=mods_directory) are handled the same way as the game itself expects.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import io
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
from tkinter import font as tkfont
from tkinter import messagebox as native_messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    from PIL import Image, ImageOps, ImageTk, ImageDraw, ImageFont
except ImportError:
    # The script-only distribution can still show local PNG and GIF covers.
    Image = ImageOps = ImageTk = ImageDraw = ImageFont = None

APP_NAME = "STS2 Mod Launcher"
LAUNCHER_VERSION = "1.4.1"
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
MAX_COVER_BYTES = 12 * 1024 * 1024
MAX_COVER_PIXELS = 24_000_000
COVER_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
COVER_WIDTH = 312
COVER_HEIGHT = 174

# One offline language preference shared with the in-game companion. Never
# change Steam's region/language or the game's settings.save language field.
LANGUAGE_PREF_NAME = "sts2_launcher_language.json"
LANGUAGE_OPTIONS = {"auto": "Auto / 自动", "zh-CN": "简体中文", "en": "English"}
_UI_LANGUAGE = "zh-CN"  # selected at startup before any user-facing UI


def ui(zh, en):
    return en if _UI_LANGUAGE == "en" else zh


def normalize_language(value):
    return value if isinstance(value, str) and value in LANGUAGE_OPTIONS else "auto"


def language_from_code(value):
    if not isinstance(value, str):
        return None
    code = value.strip().casefold().replace("_", "-")
    if code in {"zhs", "zht", "chs", "cht", "schinese", "tchinese", "chinese", "simplifiedchinese", "traditionalchinese"} or code == "zh" or code.startswith("zh-"):
        return "zh-CN"
    # All other supported Steam/game languages use our English fallback.
    if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", code) or code in {
        "english", "japanese", "koreana", "korean", "german", "french", "spanish",
        "russian", "portuguese", "brazilian", "italian", "polish", "turkish",
        "thai", "vietnamese", "ukrainian", "dutch", "swedish", "norwegian",
        "danish", "finnish", "hungarian", "romanian", "czech", "indonesian",
        "arabic", "bulgarian", "greek", "latam",
    }:
        return "en"
    return None


def read_language_preference():
    try:
        data = read_json(os.path.join(game_profile_root(), LANGUAGE_PREF_NAME))
        return normalize_language(data.get("language")) if isinstance(data, dict) else "auto"
    except (OSError, RuntimeError, ValueError):
        return "auto"


def save_language_preference(mode):
    directory = game_profile_root()
    os.makedirs(directory, exist_ok=True)
    write_json(os.path.join(directory, LANGUAGE_PREF_NAME), {"language": normalize_language(mode)})


def steam_language():
    value = os.environ.get("SteamLanguage") or os.environ.get("STEAM_LANGUAGE")
    if value:
        return value
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return winreg.QueryValueEx(key, "Language")[0]
    except (ImportError, OSError, ValueError):
        return None


def windows_language():
    try:
        buffer = ctypes.create_unicode_buffer(85)
        if KERNEL32.GetUserDefaultLocaleName(buffer, len(buffer)):
            return buffer.value
    except (AttributeError, OSError):
        pass
    return None


def resolve_language(mode, settings_path=None):
    mode = normalize_language(mode)
    if mode != "auto":
        return mode
    settings = read_json(settings_path) if settings_path else None
    game = language_from_code(settings.get("language")) if isinstance(settings, dict) else None
    return game or language_from_code(steam_language()) or language_from_code(windows_language()) or "en"


def select_ui_language(mode, settings_path=None):
    global _UI_LANGUAGE
    _UI_LANGUAGE = resolve_language(mode, settings_path)
    return _UI_LANGUAGE


def builtin_label(name):
    english = {
        "全部 Mod": "All mods", "皮肤外观": "Skins & visuals",
        "影响联机（需同步）": "Multiplayer (sync)", "本地工具与内容": "Local tools & content",
        "纯原版": "Pure vanilla", "顾问（纯净）": "Advisor (minimal)",
        "本地工具全开": "All local tools", "皮肤外观全开": "All skins & visuals",
        "影响联机全套": "All multiplayer", "当前已启用": "Currently enabled",
    }
    return ui(name, english.get(name, name))


def distinct_labels(names):
    """A custom group or preset can have the same title as a translated one."""
    labels = []
    for name in names:
        label = original = builtin_label(name)
        number = 2
        while label in labels:
            label = f"{original} [{number}]"
            number += 1
        labels.append(label)
    return labels


def localized_status(message):
    """Translate our own status prefixes only; preserve author text and IDs."""
    pairs = (
        ("工坊有待下载更新", "Workshop update pending"),
        ("本地文件已更新", "Local files updated"),
        ("Mod 自带封面", "Bundled mod cover"),
        ("工坊封面（缓存）", "Workshop cover (cached)"),
        ("Steam 工坊封面", "Steam Workshop cover"),
        ("新增　", "Added  "), ("更新　", "Updated  "),
        ("移除或暂不可读　", "Removed or temporarily unavailable  "),
    )
    for zh, en in pairs:
        for prefix in (zh, en):
            if message == prefix or (message.startswith(prefix) and
                    (prefix.endswith((" ", "　")) or message[len(prefix):].startswith(" "))):
                return ui(zh, en) + message[len(prefix):]
    return message

# App-only appearance settings. Existing configurations default to the approved dark theme.
APPEARANCE_LABELS = {"dark": "深色", "light": "浅色", "system": "跟随系统"}


def appearance_labels():
    return {"dark": ui("深色", "Dark"), "light": ui("浅色", "Light"), "system": ui("跟随系统", "System")}
BASE_COLOR_KEYS = ("BACKGROUND", "PANEL", "INSET", "OUTLINE", "BUTTON", "TEXT",
                   "MUTED", "GOLD", "HIGHLIGHT", "ACCENT")
THEMES = {
    "dark": {
        "BACKGROUND":"#131d24", "PANEL":"#1e2a32", "INSET":"#162129",
        "OUTLINE":"#364951", "BUTTON":"#293b44", "TEXT":"#e7ece9",
        "MUTED":"#9fb2b8", "GOLD":"#dfbe84", "HIGHLIGHT":"#36534e", "ACCENT":"#9bcbbc",
        "HEADING":"#24323b", "EVEN":"#1c2932", "ODD":"#202e36",
        "SELECT_TEXT":"#f0e6ce", "GROUP_SELECTED":"#e0f0e6", "FOCUS":"#dab77d",
        "HOVER":"#344b52", "HOVER_TEXT":"#f8eddb", "DISABLED":"#70838b",
        "BUTTON_EDGE":"#344a52", "HOVER_EDGE":"#57756f", "PRESSED":"#1e3038", "PRESSED_EDGE":"#4c6868",
        "DISABLED_BG":"#202d35", "DISABLED_EDGE":"#293943",
        "PRIMARY":"#dfbe84", "PRIMARY_EDGE":"#e8c890", "PRIMARY_TEXT":"#2b251b",
        "PRIMARY_HOVER":"#efd49e","PRIMARY_HOVER_EDGE":"#f2dcae","PRIMARY_PRESSED":"#c4a16c",
        "PRIMARY_PRESSED_EDGE":"#d8b982","PRIMARY_FOCUS":"#fff0c7",
        "FILTER_HOVER":"#2b3d43","FILTER_HOVER_EDGE":"#394c50","FILTER_PRESSED":"#263a40",
        "ACTIVE_FILTER":"#2d4a47","ACTIVE_FILTER_EDGE":"#54766b","ACTIVE_FILTER_TEXT":"#c8eadc",
        "ACTIVE_FILTER_HOVER":"#385951","ACTIVE_FILTER_HOVER_EDGE":"#709b88",
        "SCROLL":"#4a6064","SCROLL_HOVER":"#688282","SCROLL_PRESSED":"#7b9690",
        "MENU":"#26343b","ROW_WARN":"#e7c385","ROW_DISABLED":"#a5b5b9",
        "MARK_FILL":"#304945","MARK_EDGE":"#4e7165","CURVE":"#b49b6d",
    },
    "light": {
        "BACKGROUND":"#e8eeea", "PANEL":"#f3f6f0", "INSET":"#e8eee8",
        "OUTLINE":"#c5d2ca", "BUTTON":"#e2eae3", "TEXT":"#263d39",
        "MUTED":"#526b64", "GOLD":"#8d5e24", "HIGHLIGHT":"#d1e5d9", "ACCENT":"#29685a",
        "HEADING":"#dfe8e1", "EVEN":"#f0f4ee", "ODD":"#e8efe8",
        "SELECT_TEXT":"#244c40", "GROUP_SELECTED":"#244c40", "FOCUS":"#9b753d",
        "HOVER":"#d2e5d8", "HOVER_TEXT":"#203f34", "DISABLED":"#86958c",
        "BUTTON_EDGE":"#c3d1c6", "HOVER_EDGE":"#90b3a0", "PRESSED":"#c6dcd0", "PRESSED_EDGE":"#8aab9b",
        "DISABLED_BG":"#e9eee9", "DISABLED_EDGE":"#d8e0d9",
        "PRIMARY":"#e6c68f", "PRIMARY_EDGE":"#c7a769", "PRIMARY_TEXT":"#40311b",
        "PRIMARY_HOVER":"#efcf98","PRIMARY_HOVER_EDGE":"#bea06c","PRIMARY_PRESSED":"#d5b47e",
        "PRIMARY_PRESSED_EDGE":"#b49359","PRIMARY_FOCUS":"#895f2a",
        "FILTER_HOVER":"#e4ece4","FILTER_HOVER_EDGE":"#c5d7c9","FILTER_PRESSED":"#d7e6db",
        "ACTIVE_FILTER":"#d4e7d9","ACTIVE_FILTER_EDGE":"#9bbba8","ACTIVE_FILTER_TEXT":"#245a48",
        "ACTIVE_FILTER_HOVER":"#c9e0d1","ACTIVE_FILTER_HOVER_EDGE":"#85ab96",
        "SCROLL":"#aebfb5","SCROLL_HOVER":"#8fa99a","SCROLL_PRESSED":"#789786",
        "MENU":"#f3f6f0","ROW_WARN":"#946022","ROW_DISABLED":"#60766a",
        "MARK_FILL":"#c9dfd0","MARK_EDGE":"#93b3a1","CURVE":"#b9a169",
    },
}

def normalize_appearance(value):
    return value if isinstance(value, str) and value in APPEARANCE_LABELS else "dark"

def read_system_appearance():
    """Read the Windows app colour setting; never change any system preference."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return "light" if value == 1 else "dark"
    except (ImportError, OSError, ValueError):
        return "dark"

def resolve_appearance(value):
    mode = normalize_appearance(value)
    return read_system_appearance() if mode == "system" else mode

ACTIVE_PALETTE = THEMES["dark"]
globals().update({key: ACTIVE_PALETTE[key] for key in BASE_COLOR_KEYS})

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


def resolve_enabled_keys(mods: list[dict], values, preferred=()) -> set[str]:
    """Canonical source-qualified selections; at most one copy of each Mod ID.

    Legacy ID-only configuration is migrated using the current game's enabled
    source if available. Explicit row/preset keys always take precedence.
    """
    by_pair = {key_parts(mod_key(mod)): mod_key(mod) for mod in mods}
    by_id: dict[str, list[str]] = {}
    for (mod_id, _), raw in by_pair.items():
        by_id.setdefault(mod_id, []).append(raw)
    preferred_keys = {by_pair[key_parts(raw)] for raw in preferred
                      if isinstance(raw, str) and raw.count("||") == 1 and key_parts(raw) in by_pair}
    # Sets have no stable order; prefer the currently selected copy, then a
    # deterministic source. Ordered preset lists keep their explicit priority.
    unordered = isinstance(values, (set, frozenset))
    values = ([raw for raw in values if isinstance(raw, str)]
              if isinstance(values, (list, tuple, set, frozenset)) else [])
    if unordered:
        values.sort(key=lambda raw: (raw not in preferred_keys, raw))
    chosen: dict[str, str] = {}
    for raw in values:
        if isinstance(raw, str) and raw.count("||") == 1:
            pair = key_parts(raw)
            if pair in by_pair:
                chosen.setdefault(pair[0], by_pair[pair])
    for raw in values:
        if not isinstance(raw, str) or "||" in raw:
            continue
        mid = raw.casefold()
        if mid not in chosen and mid in by_id:
            options = by_id[mid]
            chosen[mid] = next((key for key in options if key in preferred_keys), options[0])
    return set(chosen.values())


def enabled_mod_ids(keys) -> set[str]:
    return {key.split("||", 1)[0] for key in keys}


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
        raise ValueError(ui("预设太大，无法生成分享码。", 'The preset is too large to generate a share code.'))
    return SHARE_PREFIX + base64.urlsafe_b64encode(zlib.compress(payload)).decode("ascii").rstrip("=")


def decode_preset(code: str) -> tuple[str, list[str], dict]:
    code = code.strip()
    if not code.startswith(SHARE_PREFIX) or len(code) > MAX_SHARE_BYTES * 2:
        raise ValueError(ui("分享码格式不正确。", 'The share code format is invalid.'))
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
        raise ValueError(ui("分享码损坏或超出支持的长度。", 'The share code is damaged or exceeds the supported length.')) from exc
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
    raise RuntimeError(ui("找不到 Slay the Spire 2 安装目录", 'Unable to locate the Slay the Spire 2 installation.'))


def steamapps_from_game_dir(game_dir: str) -> str:
    common_dir = os.path.dirname(game_dir)
    return os.path.dirname(common_dir)


def game_profile_root() -> str:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError(ui("找不到 APPDATA 环境变量", 'APPDATA is unavailable.'))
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
        raise RuntimeError(ui("找不到 settings.save，请先正常启动一次游戏", 'settings.save not found. Start the game normally once.'))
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
                    "cover_root": os.path.join(root, os.path.relpath(dirpath, root).split(os.sep)[0]),
                    "description": data.get("description") if isinstance(data.get("description"), str) else "",
                    "version": str(data.get("version") or ""),
                    "deps": list(dict.fromkeys(dep for dep in dep_ids if dep)),
                    "affects_gameplay": bool(data.get("affects_gameplay", False)),
                }
    return sorted(found.values(), key=lambda m: (m["source"], m["name"].casefold(), m["id"].casefold()))


def _inside_directory(path: str, directory: str) -> bool:
    """Only decode files within the selected Mod's installation."""
    try:
        path = os.path.normcase(os.path.realpath(path))
        directory = os.path.normcase(os.path.realpath(directory))
        return os.path.commonpath([directory, path]) == directory
    except (OSError, ValueError):
        return False


def local_cover_paths(mod: dict) -> list[str]:
    manifest = mod["manifest"]
    directory = os.path.dirname(manifest)
    root = mod.get("cover_root") or directory
    candidates = []
    seen = set()

    def add(path: str):
        actual = os.path.realpath(path)
        key = os.path.normcase(actual)
        if (key not in seen and _inside_directory(actual, root)
                and os.path.isfile(actual) and actual.lower().endswith(COVER_EXTENSIONS)):
            candidates.append(actual)
            seen.add(key)

    data = read_json(manifest)
    if isinstance(data, dict):
        for field in ("cover", "cover_image", "preview", "preview_image", "previewImage",
                      "image", "thumbnail", "icon", "icon_path"):
            hint = data.get(field)
            if isinstance(hint, str) and hint.strip() and "://" not in hint and not os.path.isabs(hint):
                add(os.path.join(directory, hint.replace("\\", os.sep)))
                if root != directory:
                    add(os.path.join(root, hint.replace("\\", os.sep)))

    stems = (mod["id"].casefold(), "cover", "preview", "preview_image", "previewimage",
             "thumbnail", "image", "icon", "banner")
    folders = [directory, root]
    folders.extend(os.path.join(base, sub) for base in (directory, root)
                   for sub in ("images", "assets", "previews"))
    for folder in dict.fromkeys(folders):
        if not _inside_directory(folder, root):
            continue
        try:
            names = {name.casefold(): name for name in os.listdir(folder)}
        except OSError:
            continue
        for stem in stems:
            for extension in COVER_EXTENSIONS:
                name = names.get(stem + extension)
                if name:
                    add(os.path.join(folder, name))
    return candidates


def decode_cover(data: bytes) -> bytes | None:
    if not 0 < len(data) <= MAX_COVER_BYTES:
        return None
    if Image is None:
        # Without Pillow, Tk supports PNG/GIF. Reject huge dimensions before
        # handing the original bytes to its native decoder.
        if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
            width, height = struct.unpack_from(">II", data, 16)
        elif data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
            width, height = struct.unpack_from("<HH", data, 6)
        else:
            return None
        return data if 0 < width * height <= MAX_COVER_PIXELS else None

    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP", "GIF", "BMP"}:
                return None
            if not 0 < source.width * source.height <= MAX_COVER_PIXELS:
                return None
            cover = ImageOps.exif_transpose(source).convert("RGBA")
            cover.thumbnail((900, 600), getattr(Image, "Resampling", Image).LANCZOS)
            result = io.BytesIO()
            cover.save(result, format="PNG")
            return result.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def read_cover(path: str) -> bytes | None:
    try:
        if not 0 < os.path.getsize(path) <= MAX_COVER_BYTES:
            return None
        with open(path, "rb") as handle:
            return decode_cover(handle.read(MAX_COVER_BYTES + 1))
    except OSError:
        return None


def steam_preview_url_allowed(url: str) -> bool:
    # URLs originate from verified Steam UGC queries, never from a Mod's
    # arbitrary URL field. Validate every redirect as well.
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        return (parsed.scheme == "https" and parsed.port in (None, 443)
                and not parsed.username and not parsed.password
                and (host in {"steamuserimages-a.akamaihd.net", "steamcdn-a.akamaihd.net"}
                     or host == "steamusercontent.com" or host.endswith(".steamusercontent.com")
                     or host == "steamstatic.com" or host.endswith(".steamstatic.com")))
    except ValueError:
        return False


class SteamPreviewRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not steam_preview_url_allowed(newurl):
            raise ValueError(ui("工坊封面的重定向地址无效。", 'Invalid Workshop cover redirect.'))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_preview(url: str) -> bytes | None:
    if not steam_preview_url_allowed(url):
        return None
    request = Request(url, headers={"Accept": "image/*"})
    with build_opener(SteamPreviewRedirect()).open(request, timeout=4) as response:
        if not steam_preview_url_allowed(response.geturl()):
            return None
        return decode_cover(response.read(MAX_COVER_BYTES + 1))


def cache_cover(path: str, data: bytes) -> None:
    temporary = None
    try:
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".cover-", delete=False) as handle:
            temporary = handle.name
            handle.write(data)
        os.replace(temporary, path)
    except OSError:
        pass  # A cached image is optional, even when Steam's directory is read-only.
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def load_mod_cover(game_dir: str, mod: dict) -> tuple[bytes, str] | None:
    for path in local_cover_paths(mod):
        cover = read_cover(path)
        if cover:
            return cover, "Mod 自带封面"

    item = workshop_id(mod.get("workshop_id"))
    if item is None:
        return None
    cached_path = os.path.join(os.path.dirname(CONFIG_PATH), "preview_cache", f"{item}.image")
    cached = read_cover(cached_path)
    if cached:
        try:
            if (os.path.getmtime(cached_path) >= os.path.getmtime(mod["manifest"])
                    and time.time() - os.path.getmtime(cached_path) < 30 * 86400):
                return cached, "工坊封面（缓存）"
        except OSError:
            return cached, "工坊封面（缓存）"
    try:
        with SteamWorkshop(game_dir) as workshop:
            url = workshop.preview_url(item)
        cover = download_preview(url) if url else None
        if cover:
            cache_cover(cached_path, cover)
            return cover, "Steam 工坊封面"
    except Exception:
        # Offline, a removed item and an unavailable Steam API are all normal
        # conditions for a preview. They must not interrupt Mod selection.
        pass
    return (cached, "工坊封面（缓存）") if cached else None


def dependency_warnings(mods: list[dict], enabled: set[str]) -> list[str]:
    installed = {mod["id"].casefold() for mod in mods}
    enabled_keys = resolve_enabled_keys(mods, enabled)
    enabled_ids = {mod_id.casefold() for mod_id in enabled_mod_ids(enabled_keys)}
    warnings = []
    for mod in mods:
        if mod_key(mod) not in enabled_keys:
            continue
        for dep in mod["deps"]:
            dep_id = dep.casefold()
            if dep_id not in enabled_ids:
                status = ui("未启用", 'Disabled') if dep_id in installed else ui("未安装", 'Not installed')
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
            lines.append(ui(f"新增　{new['name']}", f"Added  {new['name']}"))
        elif old != new:
            version = f"（{old['version']} → {new['version']}）" if old["version"] != new["version"] else ""
            lines.append(ui(f"更新　{new['name']}{version}", f"Updated  {new['name']}{version}"))
    for key, old in before.items():
        if key not in after:
            lines.append(ui(f"移除或暂不可读　{old['name']}", f"Removed or temporarily unavailable  {old['name']}"))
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
        raise RuntimeError(ui(f"当前 Steam 客户端无法连接 {name} 接口。", f"Steam cannot connect to the {name} interface."))

    def __enter__(self):
        if not _STEAM_LOCK.acquire(timeout=1):
            raise RuntimeError(ui("Steam 正在处理上一个请求，请稍后再试。", 'Steam is processing another request. Please retry later.'))
        self.old_app = os.environ.get("SteamAppId")
        try:
            if self.old_app and self.old_app != STEAM_APP_ID:
                raise RuntimeError(ui("当前 Steam 会话对应其他游戏。", 'The current Steam session belongs to another game.'))
            os.environ["SteamAppId"] = STEAM_APP_ID
            self.api = ctypes.CDLL(self.dll_path)
            error = ctypes.create_string_buffer(1024)
            if self._bind("InitFlat", ctypes.c_int32, ctypes.c_void_p)(error) != 0:
                raise RuntimeError(ui("无法连接 Steam，请确认客户端已运行并在线。", 'Unable to connect to Steam. Make sure the client is running and online.'))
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

    def _query_verified_items(self, items: list[int], include_previews=False, timeout=7) -> dict[int, str | None]:
        u64, u32, ptr = ctypes.c_uint64, ctypes.c_uint32, ctypes.c_void_p
        create = self._bind("ISteamUGC_CreateQueryUGCDetailsRequest", u64, ptr, ctypes.POINTER(u64), u32)
        send = self._bind("ISteamUGC_SendQueryUGCRequest", u64, ptr, u64)
        result = self._bind("ISteamUGC_GetQueryUGCResult", ctypes.c_bool, ptr, u64, u32, ptr)
        release = self._bind("ISteamUGC_ReleaseQueryUGCRequest", ctypes.c_bool, ptr, u64)
        ids = (u64 * len(items))(*items)
        query = create(self.ugc, ids, len(items))
        if query in (0, 0xFFFFFFFFFFFFFFFF):
            raise RuntimeError(ui("Steam 无法建立工坊查询。", 'Steam could not create a Workshop query.'))
        try:
            call = send(self.ugc, query)
            data = self._call_results({call: 3401}, timeout).get(call, b"")  # SteamUGCQueryCompleted_t
            if len(data) < 16:
                raise RuntimeError(ui("Steam 未返回工坊条目信息。", 'Steam did not return Workshop item details.'))
            response_query, status, count = struct.unpack_from("<QiI", data)
            if response_query != query or status != 1:
                raise RuntimeError(ui("工坊条目查询失败。", 'Workshop item query failed.'))
            verified = {}
            get_preview = self._bind("ISteamUGC_GetQueryUGCPreviewURL", ctypes.c_bool,
                                     ptr, u64, u32, ptr, u32) if include_previews else None
            wanted = set(items)
            for index in range(min(count, len(items))):
                # Read the fixed SteamUGCDetails_t header; reserve space for the SDK's
                # description, tag, and filename storage that follows it.
                details = ctypes.create_string_buffer(32768)
                if result(self.ugc, query, index, details):
                    item, ok, _kind, _creator, consumer = struct.unpack_from("<QiiII", details)
                    if item in wanted and ok == 1 and consumer == int(WORKSHOP_APP_ID):
                        url = None
                        if get_preview is not None:
                            buffer = ctypes.create_string_buffer(4096)
                            if get_preview(self.ugc, query, index, buffer, len(buffer)):
                                url = buffer.value.decode("utf-8", errors="replace")
                        verified[item] = url
            return verified
        finally:
            release(self.ugc, query)

    def _verify_items(self, items: list[int]) -> set[int]:
        return set(self._query_verified_items(items))

    def preview_url(self, item: int) -> str | None:
        is_online = self._bind("ISteamUser_BLoggedOn", ctypes.c_bool, ctypes.c_void_p)
        if not is_online(self.user):
            return None
        return self._query_verified_items([item], include_previews=True, timeout=3).get(item)

    def download(self, items: list[int], subscribe: bool) -> dict[int, tuple[bool, str]]:
        is_online = self._bind("ISteamUser_BLoggedOn", ctypes.c_bool, ctypes.c_void_p)
        if not is_online(self.user):
            raise RuntimeError(ui("Steam 当前离线。请联网后重试。", 'Steam is offline. Reconnect and retry.'))
        verified = self._verify_items(items)
        results = {item: (False, ui("无法确认它属于《杀戮尖塔 2》工坊", 'This item could not be verified as a Slay the Spire 2 Workshop item.')) for item in items if item not in verified}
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
                    results[item] = (False, ui("Steam 未接受订阅请求", 'Steam did not accept the subscription request.'))
            elif subscribe and state & ITEM_INSTALLED and not state & ITEM_NEEDS_UPDATE:
                results[item] = (True, ui("当前已安装，无待下载更新", 'Installed; no pending update.'))
            else:
                accepted = bool(get(self.ugc, item, False))
                results[item] = (accepted, ui("已提交 Steam 下载", 'Download requested in Steam.') if accepted else ui("Steam 未接受下载请求", 'Steam did not accept the download request.'))
        # SubscribeItem schedules the download itself, once Steam confirms the subscription.
        responses = self._call_results(dict.fromkeys(subscriptions, 1313), 7)
        for call, item in subscriptions.items():
            reply = responses.get(call, b"")
            if len(reply) >= 16:
                ok, confirmed = struct.unpack_from("<i4xQ", reply)
                accepted = ok == 1 and confirmed == item
                results[item] = (accepted, ui("已订阅，等待 Steam 下载", 'Subscribed; waiting for Steam to download.') if accepted else ui(f"Steam 订阅失败（{ok}）", f"Steam subscription failed ({ok})"))
            else:
                results[item] = (False, ui("已发送订阅请求，Steam 尚未确认", 'Subscription requested; waiting for Steam confirmation.'))
        return results


def enabled_keys_from_settings(settings_path: str) -> set[str]:
    data = read_json(settings_path) or {}
    entries = (((data.get("mod_settings") or {}).get("mod_list")) or [])
    result = set()
    for entry in entries:
        if isinstance(entry, dict) and entry.get("is_enabled") and isinstance(entry.get("id"), str):
            source = entry.get("source")
            result.add(f"{entry['id']}||{source}" if source in {"mods_directory", "steam_workshop"} else entry["id"])
    return result


def enabled_ids_from_settings(settings_path: str) -> set[str]:
    return enabled_mod_ids(enabled_keys_from_settings(settings_path))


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
        raise RuntimeError(ui("settings.save 无法解析为 JSON", 'settings.save could not be parsed as JSON.'))
    mod_settings = data.get("mod_settings")
    if not isinstance(mod_settings, dict):
        mod_settings = {}
        data["mod_settings"] = mod_settings
    old_list = mod_settings.get("mod_list")
    if not isinstance(old_list, list):
        old_list = []
    mod_by_key = {(m["id"].casefold(), m["source"]): m for m in mods}
    enabled_keys = resolve_enabled_keys(mods, enabled, enabled_keys_from_settings(settings_path))
    enabled_ids = {mid.casefold() for mid in enabled_mod_ids(enabled_keys)}

    def make_entry(mod: dict) -> dict:
        return {
            "id": mod["id"],
            "is_enabled": (not vanilla) and mod_key(mod) in enabled_keys,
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
        if vanilla or mod_id.casefold() in enabled_ids:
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
        raise ValueError(ui('Steam 启动参数缺少原版游戏命令。请使用「Steam 启动入口」复制完整设置。', 'The Steam launch option is missing the original game command. Copy the complete option from Steam setup.'))
    return command


def launch_game(game_dir: str, steam_command: list[str] | None = None):
    if steam_command:
        # Steam already created this session. Launch its original command in the same session.
        return subprocess.Popen(steam_command, cwd=game_dir)
    uri = f"steam://rungameid/{STEAM_APP_ID}"
    try:
        os.startfile(uri)
    except OSError as exc:
        raise RuntimeError(ui("无法打开 Steam。请先启动 Steam 客户端。", 'Unable to open Steam. Start the Steam client first.')) from exc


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
    current_keys = resolve_enabled_keys(mods, current_enabled)
    initial_order = list(initial_order or [mod_key(m) for m in mods])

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
        "当前已启用": {"enabled": sorted(enabled_mod_ids(current_keys)),
                      "order": [key for key in initial_order if key in current_keys], "note": "首次运行时从 settings.save 读取"},
    }
    return {
        "version": 2,
        "groups": groups,
        "presets": presets,
        "last_selected": sorted(enabled_mod_ids(current_keys)),
        "last_selected_keys": sorted(current_keys),
        "order": initial_order,
        "translate_enabled": False,
        "appearance": "dark",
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
    # Keep ID-only last_selected for older versions, but actual selection is
    # source-qualified from now on. No unrelated preset/group data is replaced.
    if not isinstance(data.get("last_selected_keys"), list):
        data["last_selected_keys"] = sorted(resolve_enabled_keys(mods, data["last_selected"], current_enabled))
    data.setdefault("order", config_order_from_settings(settings_path, mods) if settings_path else [mod_key(m) for m in mods])
    data.setdefault("translate_enabled", False)
    data.setdefault("translations", {})
    data.setdefault("aliases", {})
    data.setdefault("notes", {})
    data.setdefault("auto_update_notices", True)
    data.setdefault("acknowledged_workshop_updates", {})
    data["appearance"] = normalize_appearance(data.get("appearance"))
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


def installed_storage_key(here: str) -> str | None:
    """Separate persistent data from folders that the game scans as manifests.

    A downloaded ZIP outside an actual mod tree remains portable, even if it
    contains the companion manifest. Workshop item IDs are stable across Steam
    library moves; local installations use their own directory identity.
    """
    current = os.path.abspath(here)
    while True:
        parent = os.path.dirname(current)
        if parent == current:
            return None
        if os.path.basename(current).casefold() == "mods" and os.path.isfile(
                os.path.join(parent, "SlayTheSpire2.exe")):
            identity = os.path.normcase(os.path.realpath(here)).encode("utf-8")
            return "local-" + hashlib.sha256(identity).hexdigest()[:16]
        if os.path.basename(parent) == WORKSHOP_APP_ID:
            content_dir = os.path.dirname(parent)
            if (os.path.basename(content_dir).casefold() == "content"
                    and os.path.basename(os.path.dirname(content_dir)).casefold() == "workshop"
                    and workshop_id(os.path.basename(current)) is not None):
                return "workshop-" + os.path.basename(current)
        current = parent


def migrate_installed_storage(directory: str, user_root: str) -> None:
    """Copy legacy preferences and backups before removing the manifest conflict.

    Never overwrite newer preferences or discard legacy data. A read-only
    legacy installation can still be migrated; the old file is left intact if
    renaming it is not possible.
    """
    destination = os.path.join(directory, "launcher_config.json")
    portable = os.path.join(HERE, "launcher_config.json")
    for old_dir in (HERE, user_root):
        old = os.path.join(old_dir, "launcher_config.json")
        data = read_json(old)
        if not isinstance(data, dict) or "groups" not in data or "presets" not in data:
            continue
        if not os.path.exists(destination):
            write_json(destination, data)
        if old_dir != HERE:
            # Previous read-only fallback can seed a new install-specific
            # directory, but its shared configuration must not be moved.
            continue
        legacy_data = read_json(destination)
        if legacy_data != data:
            digest = hashlib.sha256(json.dumps(data, sort_keys=True,
                ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
            archive = os.path.join(directory, f"launcher_config-legacy-{digest}.bak")
            if not os.path.exists(archive):
                write_json(archive, data)
            if read_json(archive) != data:
                raise OSError(ui("无法验证旧版启动器配置备份。", 'Unable to verify the legacy launcher configuration backup.'))
        copied_all = True
        for folder, valid in (
            ("backups", lambda name: name.startswith("settings.save.") and name.endswith(".bak")),
            ("preview_cache", lambda name: name.endswith(".image")),
        ):
            source_dir = os.path.join(HERE, folder)
            if not os.path.isdir(source_dir):
                continue
            output_dir = os.path.join(directory, folder)
            os.makedirs(output_dir, exist_ok=True)
            for name in os.listdir(source_dir):
                source = os.path.join(source_dir, name)
                if not valid(name) or not os.path.isfile(source) or not _inside_directory(source, source_dir):
                    continue
                target = os.path.join(output_dir, name)
                try:
                    if not os.path.exists(target):
                        shutil.copy2(source, target)
                    elif folder == "backups":
                        # Keep colliding historical backups too, without
                        # overwriting a newer user's backup.
                        with open(source, "rb") as f:
                            source_hash = hashlib.sha256(f.read()).hexdigest()
                        with open(target, "rb") as f:
                            target_hash = hashlib.sha256(f.read()).hexdigest()
                        if source_hash != target_hash:
                            alternate = os.path.join(output_dir, name + "." + source_hash[:12] + ".bak")
                            if not os.path.exists(alternate):
                                shutil.copy2(source, alternate)
                except OSError:
                    # A locked cache or legacy backup must not prevent opening
                    # the manager. Leave the old directory untouched.
                    copied_all = False
        # STS2 probes *.json in the mod folder. Archive only our own config,
        # after a verified copy, with a non-JSON suffix; never delete it.
        archived = portable + ".migrated"
        counter = 1
        while os.path.exists(archived):
            archived = portable + f".migrated-{counter}"
            counter += 1
        if copied_all:
            try:
                os.rename(portable, archived)
            except OSError:
                pass
        break


def configure_storage() -> None:
    global CONFIG_PATH, BACKUP_DIR
    user_data = os.environ.get("APPDATA") or os.path.expanduser("~")
    user_root = os.path.join(user_data, "STS2ModLauncher")
    installed = installed_storage_key(HERE)
    if installed:
        directory = os.path.join(user_root, installed)
        os.makedirs(directory, exist_ok=True)
        migrate_installed_storage(directory, user_root)
        CONFIG_PATH = os.path.join(directory, "launcher_config.json")
        BACKUP_DIR = os.path.join(directory, "backups")
        return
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
        directory = user_root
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
            role = ui("主屏", 'Primary') if primary else ui("副屏", 'Secondary')
            label = ui(f"显示器 {screen_number} · {role} · {width}×{height}", f"Monitor {screen_number} · {role} · {width}×{height}")
            displays.append((not primary, label, device.identity or monitor.name))
        return True

    previous = dpi_context(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    try:
        if not enumerate_monitors(None, None, collect, 0):
            raise OSError(ui("无法获取当前连接的显示器。", 'Unable to enumerate connected monitors.'))
    finally:
        if previous:
            dpi_context(previous)
    return [(identity, label) for _secondary, label, identity in sorted(displays)]


def centered_dialog_bounds(owner: tuple[int, int, int, int],
                           work: tuple[int, int, int, int],
                           size: tuple[int, int],
                           margin: int = 12) -> tuple[int, int, int, int]:
    """Return a parent-centered outer HWND rectangle, clamped to one monitor.

    All arguments are in the same coordinate space, including negative
    virtual-desktop origins. The returned tuple is x, y, width, height.
    """
    left, top, right, bottom = work
    work_width, work_height = right - left, bottom - top
    if work_width <= 0 or work_height <= 0:
        raise ValueError("Invalid monitor work area")
    margin = max(0, min(margin, (min(work_width, work_height) - 1) // 2))
    width = max(1, min(size[0], work_width - 2 * margin))
    height = max(1, min(size[1], work_height - 2 * margin))
    x = (owner[0] + owner[2] - width) // 2
    y = (owner[1] + owner[3] - height) // 2
    x = min(max(x, left + margin), right - margin - width)
    y = min(max(y, top + margin), bottom - margin - height)
    return x, y, width, height


def _tk_hwnd(window) -> int:
    # Tk widgets have a child HWND inside an outer decorated window.
    ancestor = USER32.GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    hwnd = window.winfo_id()
    return ancestor(hwnd, 2) or hwnd  # GA_ROOT, not GA_ROOTOWNER


def _native_center_dialog(dialog, owner) -> bool:
    """Use native physical rectangles, not Tk's single-screen geometry offsets."""
    dialog_hwnd, owner_hwnd = _tk_hwnd(dialog), _tk_hwnd(owner)
    owner_visible = bool(owner.winfo_viewable())
    dpi_context = USER32.SetThreadDpiAwarenessContext
    dpi_context.argtypes = (ctypes.c_void_p,)
    dpi_context.restype = ctypes.c_void_p
    window_rect = USER32.GetWindowRect
    window_rect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    window_rect.restype = wintypes.BOOL
    monitor_from_window = USER32.MonitorFromWindow
    monitor_from_window.argtypes = (wintypes.HWND, wintypes.DWORD)
    monitor_from_window.restype = wintypes.HANDLE
    monitor_info = USER32.GetMonitorInfoW
    monitor_info.argtypes = (wintypes.HANDLE, ctypes.POINTER(MonitorInfo))
    monitor_info.restype = wintypes.BOOL
    set_position = USER32.SetWindowPos
    set_position.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wintypes.UINT)
    set_position.restype = wintypes.BOOL
    previous = dpi_context(ctypes.c_void_p(-4))
    if not previous:
        return False
    try:
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        monitor = monitor_from_window(owner_hwnd, 2)  # nearest monitor
        if not monitor or not monitor_info(monitor, ctypes.byref(info)):
            return False
        work = (info.work.left, info.work.top, info.work.right, info.work.bottom)
        bounds = wintypes.RECT()
        parent_bounds = wintypes.RECT()
        if not window_rect(dialog_hwnd, ctypes.byref(bounds)):
            return False
        owner_rect = work
        if owner_visible and window_rect(owner_hwnd, ctypes.byref(parent_bounds)):
            owner_rect = (parent_bounds.left, parent_bounds.top, parent_bounds.right, parent_bounds.bottom)
        size = (bounds.right - bounds.left, bounds.bottom - bounds.top)
        x, y, width, height = centered_dialog_bounds(owner_rect, work, size)
        # No z-order changes, no permanent topmost state. All coordinates
        # are physical pixels within the owner's real monitor work area.
        flags = 0x0004 | 0x0010 | 0x0200
        if (width, height) == size:
            flags |= 0x0001
        return bool(set_position(dialog_hwnd, None, x, y, width, height, flags))
    finally:
        dpi_context(previous)


def new_dialog(owner, title: str):
    dialog = tk.Toplevel(owner)
    dialog.withdraw()
    dialog.title(title)
    dialog.configure(background=BACKGROUND)
    if owner.winfo_viewable():
        dialog.transient(owner)
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    return dialog


def show_dialog(dialog, owner, *, modal: bool = False, focus=None) -> None:
    """Build while withdrawn, then map and center before giving it focus."""
    previous_grab = owner.grab_current() if modal else None
    previous_focus = owner.focus_get()
    owner.update_idletasks()
    dialog.update_idletasks()
    # Provisional single-screen placement avoids a visible top-left flash.
    # Native centering below handles different DPI and negative coordinates.
    sw, sh = dialog.winfo_screenwidth(), dialog.winfo_screenheight()
    width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
    owner_rect = (owner.winfo_rootx(), owner.winfo_rooty(),
                  owner.winfo_rootx() + owner.winfo_width(), owner.winfo_rooty() + owner.winfo_height())
    if not owner.winfo_viewable():
        owner_rect = (0, 0, sw, sh)
    x, y, width, height = centered_dialog_bounds(owner_rect, (0, 0, sw, sh), (width, height))
    dialog.geometry(f"{width}x{height}+{x}+{y}")
    alpha = None
    try:
        alpha = dialog.attributes("-alpha")
        dialog.attributes("-alpha", 0.0)
    except tk.TclError:
        pass
    try:
        dialog.deiconify()
        dialog.update_idletasks()
        try:
            _native_center_dialog(dialog, owner)
            dialog.update_idletasks()
            # A DPI transition can resize a mapped Tk window. Measure again
            # once, without becoming an ongoing window-management hook.
            _native_center_dialog(dialog, owner)
        except (OSError, AttributeError, ValueError, tk.TclError):
            pass
    finally:
        if alpha is not None:
            try:
                dialog.attributes("-alpha", alpha)
            except tk.TclError:
                pass
    dialog.lift()
    if modal:
        dialog.grab_set()

        def restore_grab():
            try:
                if previous_grab is not None and previous_grab.winfo_exists() and owner.grab_current() is None:
                    previous_grab.grab_set()
                if previous_focus is not None and previous_focus.winfo_exists():
                    previous_focus.focus_set()
            except (KeyError, tk.TclError):
                pass

        def on_destroy(event):
            if event.widget is dialog:
                try:
                    owner.after_idle(restore_grab)
                except tk.TclError:
                    pass

        dialog.bind("<Destroy>", on_destroy, add="+")
    (focus or dialog).focus_set()


def _question_dialog(parent, title: str, message: str, choices, default: str) -> str:
    dialog = new_dialog(parent, title)
    answer = [default]
    content = ttk.Frame(dialog, padding=18)
    content.pack(fill="both", expand=True)
    text = str(message)
    if len(text) > 600 or text.count("\n") > 10:
        log = ScrolledText(content, width=66, height=min(16, max(7, text.count("\n") + 3)), wrap="word")
        log.pack(fill="both", expand=True)
        log.insert("1.0", text)
        log.configure(state="disabled")
    else:
        ttk.Label(content, text=text, wraplength=490, justify="left").pack(anchor="w", fill="x")
    buttons = ttk.Frame(content)
    buttons.pack(fill="x", pady=(16, 0))

    def choose(value):
        answer[0] = value
        dialog.destroy()

    default_button = None
    button_values = {}
    for label, value in choices:
        widget = ttk.Button(buttons, text=label, command=lambda v=value: choose(v),
                            style="Primary.TButton" if value == choices[0][1] else "TButton")
        widget.pack(side="right", padx=(6, 0))
        button_values[widget] = value
        if value == default:
            default_button = widget
    dialog.protocol("WM_DELETE_WINDOW", lambda: choose(default))
    dialog.bind("<Escape>", lambda _event: choose(default))
    dialog.bind("<Return>", lambda _event: choose(button_values.get(dialog.focus_get(), default)))
    show_dialog(dialog, parent, modal=True, focus=default_button)
    parent.wait_window(dialog)
    return answer[0]


class CenteredMessages:
    # Keep the original Tk messagebox call semantics. Startup errors with an
    # unmapped parent use the system dialog rather than a hidden transient.
    @staticmethod
    def _show(kind, title, message, parent=None, **kwargs):
        if parent is None or not parent.winfo_viewable():
            return getattr(native_messagebox, kind)(title, message, parent=parent, **kwargs)
        if kind == "askyesno":
            return _question_dialog(parent, title, message, ((ui("是", 'Yes'), "yes"), (ui("否", 'No'), "no")),
                                    kwargs.get("default", "no")) == "yes"
        if kind == "askokcancel":
            return _question_dialog(parent, title, message, ((ui("确定", 'OK'), "ok"), (ui("取消", 'Cancel'), "cancel")),
                                    kwargs.get("default", "cancel")) == "ok"
        return _question_dialog(parent, title, message, ((ui("确定", 'OK'), "ok"),), "ok")

    def showinfo(self, title, message, **kwargs):
        return self._show("showinfo", title, message, **kwargs)

    def showerror(self, title, message, **kwargs):
        return self._show("showerror", title, message, **kwargs)

    def askyesno(self, title, message, **kwargs):
        return self._show("askyesno", title, message, **kwargs)

    def askokcancel(self, title, message, **kwargs):
        return self._show("askokcancel", title, message, **kwargs)


class CenteredInputs:
    @staticmethod
    def askstring(title, prompt, initialvalue="", *, parent):
        dialog = new_dialog(parent, title)
        result = [None]
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=prompt, wraplength=490).pack(anchor="w", fill="x")
        entry = ttk.Entry(body, width=48)
        entry.insert(0, initialvalue or "")
        entry.selection_range(0, "end")
        entry.pack(fill="x", pady=(10, 14))
        controls = ttk.Frame(body)
        controls.pack(fill="x")

        def accept():
            result[0] = entry.get()
            dialog.destroy()

        ttk.Button(controls, text=ui("确定", 'OK'), command=accept, style="Primary.TButton").pack(side="right")
        ttk.Button(controls, text=ui("取消", 'Cancel'), command=dialog.destroy).pack(side="right", padx=6)
        dialog.bind("<Return>", lambda _event: accept())
        show_dialog(dialog, parent, modal=True, focus=entry)
        parent.wait_window(dialog)
        return result[0]


messagebox = CenteredMessages()
simpledialog = CenteredInputs()


# ----------------------------------------------------------------------- GUI
def _button_assets(root: tk.Tk, style: ttk.Style, mode: str) -> None:
    """Keep both sets of native ttk button surfaces alive across theme toggles."""
    if Image is None or ImageTk is None:
        return
    p=ACTIVE_PALETTE
    scale=max(1.,min(2.,root.winfo_fpixels("1i")/96.))
    radius=round(7*scale)
    side=max(24,radius*2+8)
    cache=getattr(root,"_launcher_theme_images",{})
    root._launcher_theme_images=cache
    cache_key=(mode,radius)
    layouts=cache.get(cache_key)
    if layouts is None:
        layouts=[]
        def make(fill,border):
            im=Image.new("RGBA",(side*2,side*2))
            ImageDraw.Draw(im).rounded_rectangle((1,1,im.width-2,im.height-2),radius=radius*2,
                fill=p[fill],outline=p[border],width=max(2,round(scale*2)))
            return ImageTk.PhotoImage(im.resize((side,side),getattr(Image,"Resampling",Image).LANCZOS),master=root)
        specs=(
            ("TButton",(("BUTTON","BUTTON_EDGE"),("HOVER","HOVER_EDGE"),("PRESSED","PRESSED_EDGE"),
                         ("DISABLED_BG","DISABLED_EDGE"),("BUTTON","FOCUS"))),
            ("Primary.TButton",(("PRIMARY","PRIMARY_EDGE"),("PRIMARY_HOVER","PRIMARY_HOVER_EDGE"),
                    ("PRIMARY_PRESSED","PRIMARY_PRESSED_EDGE"),("DISABLED_BG","DISABLED_EDGE"),("PRIMARY","PRIMARY_FOCUS"))),
            ("Filter.TButton",(("PANEL","PANEL"),("FILTER_HOVER","FILTER_HOVER_EDGE"),
                    ("FILTER_PRESSED","PRESSED_EDGE"),("DISABLED_BG","DISABLED_BG"),("PANEL","FOCUS"))),
            ("ActiveFilter.TButton",(("ACTIVE_FILTER","ACTIVE_FILTER_EDGE"),("ACTIVE_FILTER_HOVER","ACTIVE_FILTER_HOVER_EDGE"),
                    ("ACTIVE_FILTER","ACTIVE_FILTER_EDGE"),("DISABLED_BG","DISABLED_EDGE"),("ACTIVE_FILTER","FOCUS"))),
        )
        for name,pairs in specs:
            element=f"STS2.{mode}.{radius}.{name.replace('.','_')}.surface"
            try:
                images=[make(*pair) for pair in pairs]
                normal,hover,pressed,disabled,focused=images
                style.element_create(element,"image",normal,("disabled",disabled),("pressed",pressed),
                    ("active",hover),("focus",focused),border=radius+2,padding=0,sticky="nswe")
                layouts.append((name,element,images))
            except tk.TclError:
                continue
        cache[cache_key]=layouts
    for name,element,_images in layouts:
        style.layout(name,[(element,{"sticky":"nswe","children":[
            ("Button.padding",{"sticky":"nswe","children":[("Button.label",{"sticky":"nswe"})]})]})])


def apply_launcher_theme(root: tk.Tk, mode: str = "dark") -> None:
    """Apply light/dark appearance without rebuilding any widgets or changing state."""
    global ACTIVE_PALETTE
    mode=resolve_appearance(mode)
    ACTIVE_PALETTE=THEMES[mode]
    p=ACTIVE_PALETTE
    globals().update({key:p[key] for key in BASE_COLOR_KEYS})
    root._launcher_effective_appearance=mode
    root.configure(background=BACKGROUND)
    families=set(tkfont.families(root))
    default_font=tkfont.nametofont("TkDefaultFont",root=root)
    family=next((n for n in ("Microsoft YaHei UI","Microsoft YaHei","Noto Sans CJK SC","Segoe UI")
                 if n in families),default_font.actual("family"))
    for name in ("TkDefaultFont","TkTextFont","TkMenuFont","TkHeadingFont"):
        tkfont.nametofont(name,root=root).configure(family=family,size=10)
    root._launcher_font_family=family
    for pattern,color in (
        ("*Background",BACKGROUND),("*Foreground",TEXT),("*Entry.background",INSET),("*Entry.foreground",TEXT),
        ("*Text.background",INSET),("*Text.foreground",TEXT),("*Listbox.background",PANEL),("*Listbox.foreground",TEXT),
        ("*Listbox.selectBackground",HIGHLIGHT),("*Listbox.selectForeground",p["SELECT_TEXT"]),
        ("*selectBackground",HIGHLIGHT),("*selectForeground",p["SELECT_TEXT"]),("*insertBackground",ACCENT),
        ("*highlightBackground",OUTLINE),("*Scrollbar.background",p["SCROLL"]),("*Scrollbar.troughColor",PANEL),
        ("*Scrollbar.activeBackground",p["SCROLL_HOVER"]),("*Menu.background",p["MENU"]),("*Menu.foreground",TEXT),
        ("*Menu.activeBackground",HIGHLIGHT),("*Menu.activeForeground",p["SELECT_TEXT"]),
        ("*TCombobox*Listbox.background",PANEL),("*TCombobox*Listbox.foreground",TEXT),
        ("*TCombobox*Listbox.selectBackground",HIGHLIGHT),("*TCombobox*Listbox.selectForeground",p["SELECT_TEXT"]),
    ):
        root.option_add(pattern,color)
    style=ttk.Style(root)
    if style.theme_use()!="clam":style.theme_use("clam")
    style.configure(".",background=BACKGROUND,foreground=TEXT,bordercolor=OUTLINE,
                    lightcolor=BACKGROUND,darkcolor=BACKGROUND,troughcolor=INSET,font=default_font)
    for name,color in (("TFrame",BACKGROUND),("Panel.TFrame",PANEL),("Inset.TFrame",INSET)):
        style.configure(name,background=color)
    for name,back,fore,size,bold in (
        ("TLabel",BACKGROUND,TEXT,10,False),("Panel.TLabel",PANEL,TEXT,10,False),
        ("Muted.TLabel",BACKGROUND,MUTED,10,False),("PanelMuted.TLabel",PANEL,MUTED,10,False),
        ("Title.TLabel",BACKGROUND,TEXT,17,True),("Section.TLabel",PANEL,TEXT,12,True),
        ("DetailTitle.TLabel",PANEL,TEXT,14,True),("Metric.TLabel",PANEL,ACCENT,19,True),
        ("Healthy.TLabel",PANEL,ACCENT,10,False),("Warning.TLabel",PANEL,GOLD,10,False),
        ("Small.TLabel",PANEL,MUTED,9,False)):
        style.configure(name,background=back,foreground=fore,font=(family,size,"bold" if bold else "normal"))
    style.configure("TButton",background=BUTTON,foreground=TEXT,padding=(10,6),width=0,borderwidth=0,relief="flat")
    style.map("TButton",background=[("disabled",PANEL),("pressed",INSET),("active",p["HOVER"])],
              foreground=[("disabled",p["DISABLED"]),("active",p["HOVER_TEXT"])])
    style.configure("Primary.TButton",background=p["PRIMARY"],foreground=p["PRIMARY_TEXT"],
                    font=(family,11,"bold"),padding=(22,10),width=-13,borderwidth=0)
    style.map("Primary.TButton",background=[("disabled",BUTTON),("pressed",p["PRIMARY_PRESSED"]),("active",p["PRIMARY_HOVER"])],
              foreground=[("disabled",MUTED),("active",p["PRIMARY_TEXT"])])
    style.configure("Filter.TButton",background=PANEL,foreground=MUTED,padding=(10,5),width=0,borderwidth=0)
    style.configure("ActiveFilter.TButton",background=p["ACTIVE_FILTER"],foreground=p["ACTIVE_FILTER_TEXT"],
                    padding=(10,5),width=0,borderwidth=0)
    style.configure("Display.TButton",foreground=GOLD)
    style.configure("TMenubutton",background=BUTTON,foreground=TEXT,padding=(9,6),width=0,borderwidth=0,relief="flat",arrowcolor=MUTED)
    style.map("TMenubutton",background=[("active",p["HOVER"])])
    style.configure("TCheckbutton",background=BACKGROUND,foreground=TEXT,indicatorcolor=INSET,padding=(3,3))
    style.map("TCheckbutton",background=[("active",BACKGROUND)],indicatorcolor=[("selected",ACCENT),("!selected",INSET)])
    style.configure("TCombobox",fieldbackground=INSET,background=BUTTON,foreground=TEXT,arrowcolor=ACCENT,padding=(8,5),borderwidth=1)
    style.map("TCombobox",fieldbackground=[("readonly",INSET),("disabled",PANEL)],
              foreground=[("readonly",TEXT),("disabled",MUTED)],selectbackground=[("readonly",INSET)],selectforeground=[("readonly",TEXT)])
    style.configure("TEntry",fieldbackground=INSET,foreground=TEXT,padding=(8,5),borderwidth=1)
    style.map("TEntry",bordercolor=[("focus",ACCENT)])
    style.configure("TPanedwindow",background=BACKGROUND,sashthickness=7)
    style.configure("TScrollbar",background=p["SCROLL"],arrowcolor=MUTED,troughcolor=PANEL,bordercolor=PANEL,
                    lightcolor=PANEL,darkcolor=PANEL,borderwidth=0,arrowsize=11)
    for orient in ("Vertical","Horizontal"):
        name=f"Slim.{orient}.TScrollbar"
        style.layout(name,[(f"{orient}.Scrollbar.trough",{"sticky":"nswe","children":[
            (f"{orient}.Scrollbar.thumb",{"expand":"1","sticky":"nswe"})]})])
        style.configure(name,background=p["SCROLL"],troughcolor=PANEL,bordercolor=PANEL,
            lightcolor=p["SCROLL"],darkcolor=p["SCROLL"],borderwidth=0,width=8,arrowsize=8)
        style.map(name,background=[("active",p["SCROLL_HOVER"]),("pressed",p["SCROLL_PRESSED"])])
    style.configure("Selection.Horizontal.TProgressbar",background=ACCENT,troughcolor=INSET,
                    bordercolor=INSET,lightcolor=ACCENT,darkcolor=ACCENT,thickness=5)
    style.configure("Treeview",background=PANEL,fieldbackground=PANEL,foreground=TEXT,
                    rowheight=max(36,default_font.metrics("linespace")+17),bordercolor=PANEL,borderwidth=0,relief="flat")
    style.configure("Treeview.Heading",background=p["HEADING"],foreground=MUTED,font=(family,9,"bold"),
                    padding=(6,7),relief="flat",borderwidth=0)
    style.map("Treeview",background=[("selected",HIGHLIGHT)],foreground=[("selected",p["SELECT_TEXT"])])
    style.map("Treeview.Heading",background=[("active",BUTTON)])
    _button_assets(root,style,mode)


class LauncherApp:
    def __init__(self, root: tk.Tk, steam_command: list[str] | None = None, from_game: bool = False):
        self.root = root
        self.steam_command = steam_command
        self.from_game = from_game
        self.from_steam_session = os.environ.get("SteamAppId") == STEAM_APP_ID
        self.root.title(APP_NAME)
        self.ui_scale = max(.8, min(2.0, root.winfo_fpixels("1i") / 96.0))
        avail_w = max(850, root.winfo_screenwidth() - 70)
        avail_h = max(530, root.winfo_screenheight() - 100)
        width = min(round(1410 * self.ui_scale), avail_w)
        height = min(round(810 * self.ui_scale), avail_h)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(width, round(1110 * self.ui_scale)), min(height, round(650 * self.ui_scale)))

        self.game_dir = os.path.dirname(steam_command[0]) if steam_command else detect_game_dir()
        self.steamapps = steamapps_from_game_dir(self.game_dir)
        self.settings_path = find_settings_file()
        self.language_pref = read_language_preference()
        select_ui_language(self.language_pref, self.settings_path)
        self.mods = scan_mods(self.game_dir, self.steamapps)
        current = enabled_keys_from_settings(self.settings_path)
        self.config = load_config(self.mods, current, self.settings_path)
        self.selected = resolve_enabled_keys(self.mods, self.config.get("last_selected_keys", []), current)
        valid_keys = {mod_key(m) for m in self.mods}
        self.order = [raw for raw in self.config.get("order", []) if raw in valid_keys]
        for mod in self.mods:
            raw = mod_key(mod)
            if raw not in self.order:
                self.order.append(raw)
        self.config["order"] = list(self.order)
        self.config["last_selected_keys"] = sorted(self.selected)
        self.config["last_selected"] = sorted(enabled_mod_ids(self.selected))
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
        self._cover_key = None
        self._cover_generation = 0
        self._cover_after = None
        self._pending_cover = None
        self._cover_active = False
        self._cover_cache = {}
        self._cover_data = None
        self._cover_photo = None

        self._build_ui()
        self._refresh_groups()
        self._refresh_tree()
        self._update_status()
        self._schedule_appearance_watch()
        if self.notice_var.get():
            self.root.after(200, lambda: self._check_updates(automatic=True))

    # -------------------------------------------------------------- UI build
    def _build_ui(self) -> None:
        self._appearance_watch = None
        self._effective_appearance = resolve_appearance(self.config.get("appearance"))
        apply_launcher_theme(self.root, self._effective_appearance)
        px=lambda n:max(1,round(n*self.ui_scale))
        self.search_var=tk.StringVar(value="")
        self.list_filter="all"
        self._search_after=None
        self._update_statuses=None
        self._full_columns=False
        self._row_icons={}
        self._fallback_icons={}
        self._filter_buttons={}
        self._order_buttons=[]
        self._make_fallback_icons()

        def btn(parent,text,command,style="TButton"):
            return ttk.Button(parent,text=text,command=command,style=style)
        def menu(parent,text,entries):
            w=ttk.Menubutton(parent,text=text)
            m=tk.Menu(w,tearoff=False,background=ACTIVE_PALETTE["MENU"],foreground=TEXT,
                      activebackground=HIGHLIGHT,activeforeground=ACTIVE_PALETTE["SELECT_TEXT"],borderwidth=1)
            for label,command in entries:
                if label is None:m.add_separator()
                else:m.add_command(label=label,command=command)
            w.configure(menu=m)
            return w

        header=ttk.Frame(self.root,padding=(16,12,16,7))
        header.pack(fill="x")
        mark=tk.Canvas(header,width=px(35),height=px(35),background=BACKGROUND,highlightthickness=0)
        mark.pack(side="left",padx=(0,9))
        self.brand_mark=mark
        self._draw_brand_mark()
        ttk.Label(header,text=APP_NAME,style="Title.TLabel").pack(side="left")
        ttk.Label(header,text=f"v{LAUNCHER_VERSION}",style="Muted.TLabel").pack(side="left",padx=(10,0))
        language = ttk.Frame(header)
        language.pack(side="right", padx=(12,0))
        ttk.Label(language,text=ui("语言","Language"),style="Muted.TLabel").pack(side="left",padx=(0,5))
        self.language_var = tk.StringVar(value=LANGUAGE_OPTIONS[self.language_pref])
        self.language_combo = ttk.Combobox(language,textvariable=self.language_var,
            values=list(LANGUAGE_OPTIONS.values()),state="readonly",width=12)
        self.language_combo.pack(side="left")
        self.language_combo.bind("<<ComboboxSelected>>",self._select_language)
        appearance = ttk.Frame(header)
        appearance.pack(side="right", padx=(14,0))
        ttk.Label(appearance,text=ui("外观", 'Theme'),style="Muted.TLabel").pack(side="left",padx=(0,6))
        self.appearance_var=tk.StringVar(value=appearance_labels()[self.config["appearance"]])
        self.appearance_combo=ttk.Combobox(appearance,textvariable=self.appearance_var,
            values=list(appearance_labels().values()),state="readonly",width=8)
        self.appearance_combo.pack(side="left")
        self.appearance_combo.bind("<<ComboboxSelected>>",self._select_appearance)
        ttk.Checkbutton(header,text=ui("自动提醒更新", 'Update alerts'),variable=self.notice_var,command=self._set_auto_notices).pack(side="right",padx=(10,0))
        ttk.Checkbutton(header,text=ui("自动翻译名称", 'Translate names'),variable=self.translate_var,command=self._toggle_translation).pack(side="right")
        accent=tk.Canvas(self.root,height=px(6),highlightthickness=0,background=BACKGROUND)
        accent.pack(fill="x",padx=16)
        self.brand_accent=accent
        accent.bind("<Configure>",lambda e:self._draw_accent(accent,e.width,e.height))
        toolbar=ttk.Frame(self.root,padding=(16,5,16,10))
        toolbar.pack(fill="x")
        ttk.Label(toolbar,text=ui("预设", 'Preset'),style="Muted.TLabel").pack(side="left",padx=(0,8))
        self.preset_var=tk.StringVar()
        self.preset_combo=ttk.Combobox(toolbar,textvariable=self.preset_var,state="readonly",width=17)
        self._preset_keys=[]
        self.preset_combo.pack(side="left",padx=(0,5))
        btn(toolbar,ui("应用", 'Apply'),self._apply_preset).pack(side="left",padx=(0,4))
        menu(toolbar,ui("管理预设", 'Presets'),[(ui("保存当前为预设", 'Save current preset'),self._save_preset),(ui("新建预设", 'New preset'),self._new_preset),
                                  (ui("删除预设", 'Delete preset'),self._delete_preset)]).pack(side="left",padx=(0,4))
        menu(toolbar,ui("分享码", 'Share code'),[(ui("复制预设分享码", 'Copy preset code'),self._copy_preset_code),(ui("导入分享码", 'Import code'),self._import_preset_code)]).pack(side="left")
        btn(toolbar,ui("游戏显示器", 'Monitor'),self._show_display_settings,"Display.TButton").pack(side="right",padx=(5,0))
        btn(toolbar,ui("Steam 启动入口", 'Steam setup'),self._show_steam_entry).pack(side="right",padx=(5,0))
        menu(toolbar,ui("更多工具", 'Tools'),[(ui("启动变更日志", 'Launch changelog'),self._show_launch_changes),(ui("改译名", 'Edit name'),self._edit_translation),
                                (ui("刷新 Mod 列表", 'Rescan mods'),self._reload_all)]).pack(side="right",padx=(5,0))
        btn(toolbar,ui("检查更新", 'Updates'),self._check_updates).pack(side="right",padx=(5,0))

        main=ttk.PanedWindow(self.root,orient="horizontal")
        main.pack(fill="both",expand=True,padx=16,pady=(0,8))
        self.workspace_panes=main
        left=ttk.Frame(main,width=px(ui(212,238)),style="Panel.TFrame",padding=12)
        left.pack_propagate(False)
        main.add(left,weight=0)
        top=ttk.Frame(left,style="Panel.TFrame")
        top.pack(fill="x",pady=(0,6))
        ttk.Label(top,text=ui("Mod 分组", 'Mod groups'),style="Section.TLabel").pack(side="left")
        menu(top,ui("管理", 'Manage'),[(ui("新建分组", 'New group'),self._new_group),(ui("重命名分组", 'Rename group'),self._rename_group),
                         (ui("删除分组", 'Delete group'),self._delete_group)]).pack(side="right")
        area=ttk.Frame(left,style="Panel.TFrame")
        area.pack(fill="x",pady=(5,8))
        self.group_list=tk.Listbox(area,height=6,activestyle="none",exportselection=False,background=PANEL,
            foreground=TEXT,selectbackground=HIGHLIGHT,selectforeground=ACTIVE_PALETTE["GROUP_SELECTED"],highlightthickness=0,
            borderwidth=0,relief="flat",selectborderwidth=0,font=(self.root._launcher_font_family,11))
        self.group_list.pack(side="left",fill="both",expand=True)
        scroll=ttk.Scrollbar(area,orient="vertical",style="Slim.Vertical.TScrollbar",command=self.group_list.yview)
        scroll.pack(side="right",fill="y")
        def group_scroll(first,last):
            scroll.set(first,last)
            if float(first)<=0 and float(last)>=1:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right",fill="y")
        self.group_list.configure(yscrollcommand=group_scroll)
        self.group_list.bind("<<ListboxSelect>>",self._on_group_select)
        actions=ttk.Frame(left,style="Panel.TFrame")
        actions.pack(fill="x",pady=(0,10))
        for r,c,label,command in ((0,0,ui("全选本组", 'Enable group'),self._select_group),(0,1,ui("取消本组", 'Clear group'),self._deselect_group),
                                  (1,0,ui("加入分组", 'Add to group'),self._add_to_group),(1,1,ui("移出分组", 'Remove'),self._remove_from_group)):
            btn(actions,label,command).grid(row=r,column=c,sticky="ew",padx=2,pady=2)
        actions.columnconfigure(0,weight=1);actions.columnconfigure(1,weight=1)
        self._theme_separator(left).pack(fill="x",pady=(2,11))
        ttk.Label(left,text=ui("配置概览", 'Overview'),style="Section.TLabel").pack(anchor="w",pady=(0,4))
        self.summary_total=ttk.Label(left,text="0 / 0",style="Metric.TLabel")
        self.summary_total.pack(anchor="w")
        ttk.Label(left,text=ui("已启用 / 已安装", 'Enabled / installed'),style="Small.TLabel").pack(anchor="w",pady=(0,6))
        self.selection_meter=ttk.Progressbar(left,orient="horizontal",mode="determinate",
                                           style="Selection.Horizontal.TProgressbar")
        self.selection_meter.pack(fill="x",pady=(0,11))
        self.summary_health=ttk.Label(left,text=ui("依赖检查", 'Dependencies'),style="PanelMuted.TLabel",wraplength=px(180))
        self.summary_health.pack(anchor="w",pady=(0,4))
        self.summary_updates=ttk.Label(left,text=ui("尚未检查更新", 'Updates not checked'),style="PanelMuted.TLabel",wraplength=px(180))
        self.summary_updates.pack(anchor="w",pady=3)
        self.summary_multiplayer=ttk.Label(left,text="",style="PanelMuted.TLabel",wraplength=px(180))
        self.summary_multiplayer.pack(anchor="w",pady=3)
        btn(left,ui("查看启动变更日志", 'Launch changelog'),self._show_launch_changes).pack(side="bottom",fill="x",pady=(9,0))


        center=ttk.Frame(main,style="Panel.TFrame",padding=12)
        main.add(center,weight=1)
        center.columnconfigure(0,weight=1)
        center.rowconfigure(3,weight=1)
        head=ttk.Frame(center,style="Panel.TFrame")
        head.grid(row=0,column=0,sticky="ew")
        ttk.Label(head,text=ui("已安装 Mod", 'Installed mods'),style="Section.TLabel").pack(side="left")
        self.visible_count=ttk.Label(head,text="",style="PanelMuted.TLabel")
        self.visible_count.pack(side="left",padx=(8,0))
        btn(head,ui("刷新", 'Refresh'),self._reload_all).pack(side="right")
        self.columns_button=btn(head,ui("详细列", 'More columns'),self._toggle_columns)
        self.columns_button.pack(side="right",padx=(0,5))
        search=ttk.Frame(center,style="Panel.TFrame")
        search.grid(row=1,column=0,sticky="ew",pady=(10,7))
        ttk.Label(search,text=ui("搜索", 'Search'),style="PanelMuted.TLabel").pack(side="left",padx=(0,7))
        self.search_entry=ttk.Entry(search,textvariable=self.search_var)
        self.search_entry.pack(side="left",fill="x",expand=True)
        btn(search,ui("清空", 'Clear'),lambda:self.search_var.set("")).pack(side="right",padx=(5,0))
        self.search_var.trace_add("write",self._queue_list_refresh)
        self.root.bind("<Control-f>",lambda _e:self.search_entry.focus_set())
        filters=ttk.Frame(center,style="Panel.TFrame")
        filters.grid(row=2,column=0,sticky="ew",pady=(0,8))
        for value,label in (("all",ui("全部", 'All')),("enabled",ui("已启用", 'Enabled')),("disabled",ui("未启用", 'Disabled')),
                            ("deps",ui("缺前置", 'Missing deps')),("updates",ui("更新提醒", 'Updates'))):
            w=btn(filters,label,lambda v=value:self._set_list_filter(v),
                  "ActiveFilter.TButton" if value=="all" else "Filter.TButton")
            w.pack(side="left",padx=(0,3))
            self._filter_buttons[value]=w
        table=ttk.Frame(center,style="Panel.TFrame")
        table.grid(row=3,column=0,sticky="nsew")
        table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        columns=("sel","ver","source","state","modid","groups","type","note")
        self.tree=ttk.Treeview(table,columns=columns,show="tree headings",selectmode="extended",
                               displaycolumns=("sel","ver","source","state","groups"))
        self.tree.heading("#0",text=ui("Mod 名称", 'Mod name'),anchor="w")
        self.tree.column("#0",width=px(224),minwidth=px(120),stretch=True,anchor="w")
        for col,(label,w) in {"sel":(ui("启用", 'On'),50),"ver":(ui("版本", 'Version'),76),"source":(ui("来源", 'Source'),ui(56,80)),
            "state":(ui("状态", 'Status'),ui(93,112)),"modid":("ID",170),"groups":(ui("分组", 'Group'),ui(140,156)),
            "type":(ui("玩法", 'Gameplay'),ui(48,74)),"note":(ui("备注", 'Notes'),125)}.items():
            anchor="center" if col in {"sel","source","type","ver"} else "w"
            self.tree.heading(col,text=label,anchor=anchor)
            self.tree.column(col,width=px(w),minwidth=px(42),stretch=col=="note",anchor=anchor)
        self._theme_tree_tags()
        self.tree.grid(row=0,column=0,sticky="nsew")
        ys=ttk.Scrollbar(table,orient="vertical",style="Slim.Vertical.TScrollbar",command=self.tree.yview)
        ys.grid(row=0,column=1,sticky="ns")
        xs=ttk.Scrollbar(table,orient="horizontal",style="Slim.Horizontal.TScrollbar",command=self.tree.xview)
        xs.grid(row=1,column=0,sticky="ew")
        def scroll_x(first,last):
            xs.set(first,last)
            if float(first)<=0 and float(last)>=1:xs.grid_remove()
            elif not xs.winfo_manager():xs.grid()
        self.tree.configure(yscrollcommand=ys.set,xscrollcommand=scroll_x)
        self.tree.bind("<Button-1>",self._on_tree_click)
        self.tree.bind("<<TreeviewSelect>>",self._refresh_detail)
        self.tree.bind("<space>",self._toggle_focused_with_space)

        order=ttk.Frame(center,style="Panel.TFrame")
        order.grid(row=4,column=0,sticky="ew",pady=(9,0))
        ttk.Label(order,text=ui("加载顺序", 'Load order'),style="PanelMuted.TLabel").grid(row=0,column=0,columnspan=3,sticky="w",pady=(0,4))
        for c,label,command in ((0,ui("↑ 上移", '↑ Up'),lambda:self._move_selected(-1)),(1,ui("↓ 下移", '↓ Down'),lambda:self._move_selected(1)),
                                (2,ui("置顶", 'Top'),lambda:self._move_selected("top")),(3,ui("置底", 'Bottom'),lambda:self._move_selected("bottom"))):
            w=btn(order,label,command);w.grid(row=1,column=c,sticky="ew",padx=(0,3))
            self._order_buttons.append(w);order.columnconfigure(c,weight=1)
        btn(order,ui("依赖排序", 'Sort deps'),self._smart_sort).grid(row=1,column=4,sticky="ew",padx=(0,3))
        btn(order,ui("恢复顺序", 'Reset order'),self._reset_order).grid(row=1,column=5,sticky="ew")
        order.columnconfigure(4,weight=1);order.columnconfigure(5,weight=1)
        self.order_hint=ttk.Label(center,text=ui("按当前分组调整加载顺序", 'Adjust load order in this group'),style="Small.TLabel")
        self.order_hint.grid(row=5,column=0,sticky="w",pady=(5,0))


        right=ttk.Frame(main,style="Panel.TFrame",width=px(338),padding=12)
        right.pack_propagate(False)
        main.add(right,weight=0)
        h=ttk.Frame(right,style="Panel.TFrame");h.pack(fill="x",pady=(0,8))
        ttk.Label(h,text=ui("Mod 详情", 'Mod details'),style="Section.TLabel").pack(side="left")
        ttk.Label(h,text=ui("选中项", 'Selected'),style="Small.TLabel").pack(side="right")
        self._cover_limit=(px(312),px(174))
        self._cover_resize_after=None
        self._cover_render_width=None
        cover=tk.Frame(right,height=self._cover_limit[1],background=INSET,highlightthickness=0,borderwidth=0)
        cover._appearance_surface="INSET"
        cover.pack(fill="x");cover.pack_propagate(False)
        self.cover_label=tk.Label(cover,text=ui("选择 Mod 查看封面", 'Select a mod to view its cover'),background=INSET,foreground=MUTED,
                                   borderwidth=0,wraplength=self._cover_limit[0]-20)
        self.cover_label.pack(fill="both",expand=True)
        self.cover_label.bind("<Button-1>",self._open_cover)
        cover.bind("<Configure>", self._cover_resized)
        self.cover_source=ttk.Label(right,text="",style="Small.TLabel",wraplength=self._cover_limit[0])
        self.cover_source.pack(anchor="w",pady=(5,10))
        self.detail_title=ttk.Label(right,text=ui("Mod 详情", 'Mod details'),style="DetailTitle.TLabel",justify="left",wraplength=self._cover_limit[0])
        self.detail_title.pack(fill="x",pady=(0,4))
        self.detail_meta=ttk.Label(right,text="",style="PanelMuted.TLabel",justify="left",wraplength=self._cover_limit[0])
        self.detail_meta.pack(fill="x",pady=(0,4))
        self.detail_health=ttk.Label(right,text="",style="Healthy.TLabel",justify="left",wraplength=self._cover_limit[0])
        self.detail_health.pack(fill="x",pady=(0,8))
        self._theme_separator(right).pack(fill="x",pady=(0,8))
        detail_body=ttk.Frame(right,style="Panel.TFrame")
        detail_body.pack(fill="both",expand=True)
        self.detail_text=tk.Text(detail_body,width=23,height=5,wrap="word",state="disabled",
            background=PANEL,foreground=TEXT,font="TkTextFont",relief="flat",borderwidth=0,
            padx=0,pady=0,highlightthickness=0)
        self.detail_text.pack(side="left",fill="both",expand=True)
        ds=ttk.Scrollbar(detail_body,orient="vertical",style="Slim.Vertical.TScrollbar",command=self.detail_text.yview)
        ds.pack(side="right",fill="y",padx=(6,0))
        self.detail_text.configure(yscrollcommand=ds.set)
        self.detail_text.tag_configure("section",foreground=GOLD,font=(self.root._launcher_font_family,10,"bold"),spacing1=7,spacing3=3)
        self.detail_text.tag_configure("muted",foreground=MUTED)
        self.detail_text.tag_configure("warn",foreground=ACTIVE_PALETTE["ROW_WARN"])
        detail_actions=ttk.Frame(right,style="Panel.TFrame")
        detail_actions.pack(side="bottom",fill="x",pady=(10,0),before=detail_body)
        btn(detail_actions,ui("改译名", 'Edit name'),self._edit_translation).pack(side="left")
        btn(detail_actions,ui("编辑别名 / 备注", 'Alias / notes'),self._edit_annotation).pack(side="right")

        footer=ttk.Frame(self.root,padding=(16,2,16,12))
        footer.pack(side="bottom",fill="x",before=main);footer.columnconfigure(0,weight=1)
        self.status=ttk.Label(footer,style="Muted.TLabel",wraplength=px(490))
        self.status.grid(row=0,column=0,sticky="w",padx=(0,10))
        actions=ttk.Frame(footer)
        actions.grid(row=0,column=1,sticky="e")
        for text,command,style in ((ui("全选", 'Enable all'),self._select_all,"TButton"),(ui("全不选", 'Disable all'),self._deselect_all,"TButton"),
                                  (ui("启动原版", 'Play vanilla'),self._launch_vanilla,"TButton"),(ui("启动 Mod 版", 'Play with mods'),self._launch_modded,"Primary.TButton")):
            btn(actions,text,command,style).pack(side="left",padx=3)
        self._refresh_presets()

    def _draw_accent(self,canvas,width,height):
        canvas.delete("all")
        canvas.create_line(0,height-1,width,height-1,fill=OUTLINE)
        edge=min(width*.42,430*self.ui_scale)
        canvas.create_line(0,height-1,edge*.28,height-1,edge*.59,0,edge,height-1,
                           smooth=True,fill=ACTIVE_PALETTE["CURVE"],width=max(1,round(self.ui_scale)))

    def _draw_brand_mark(self):
        canvas=self.brand_mark
        px=lambda n:max(1,round(n*self.ui_scale))
        p=ACTIVE_PALETTE
        canvas.configure(background=BACKGROUND)
        canvas.delete("all")
        canvas.create_oval(px(2),px(2),px(33),px(33),fill=p["MARK_FILL"],outline=p["MARK_EDGE"],width=px(1))
        canvas.create_line(px(10),px(24),px(9),px(15),px(16),px(10),px(26),px(14),
                           px(19),px(19),px(13),px(18),smooth=True,fill=GOLD,width=px(2),capstyle="round")
        canvas.create_oval(px(20),px(7),px(24),px(11),outline="",fill=GOLD)

    def _theme_separator(self,parent):
        widget=tk.Frame(parent,height=1,background=OUTLINE)
        widget._appearance_surface="OUTLINE"
        return widget

    def _theme_tree_tags(self):
        p=ACTIVE_PALETTE
        self.tree.tag_configure("even",background=p["EVEN"])
        self.tree.tag_configure("odd",background=p["ODD"])
        self.tree.tag_configure("warning",foreground=p["ROW_WARN"])
        self.tree.tag_configure("disabledmod",foreground=p["ROW_DISABLED"])

    def _refresh_theme_widgets(self):
        """Only recolor real controls. Keep selection, scroll, query, images and tasks."""
        p=ACTIVE_PALETTE
        self._theme_tree_tags()
        self.detail_text.tag_configure("section",foreground=GOLD)
        self.detail_text.tag_configure("muted",foreground=MUTED)
        self.detail_text.tag_configure("warn",foreground=p["ROW_WARN"])

        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)

        for widget in walk(self.root):
            try:
                if isinstance(widget,ttk.Combobox):
                    # Refresh an already-created Tk dropdown as well as future popups.
                    pop=str(widget.tk.call("ttk::combobox::PopdownWindow",str(widget)))
                    lb=pop+".f.l"
                    if widget.tk.call("winfo","exists",lb):
                        widget.tk.call(lb,"configure","-background",PANEL,"-foreground",TEXT,
                            "-selectbackground",HIGHLIGHT,"-selectforeground",p["SELECT_TEXT"])
                elif isinstance(widget,ttk.Widget):
                    continue
                elif isinstance(widget,tk.Listbox):
                    widget.configure(background=PANEL,foreground=TEXT,selectbackground=HIGHLIGHT,
                                     selectforeground=p["GROUP_SELECTED"],highlightbackground=OUTLINE)
                elif isinstance(widget,tk.Text):
                    bg=PANEL if widget is self.detail_text else INSET
                    widget.configure(background=bg,foreground=TEXT,insertbackground=ACCENT,
                                     selectbackground=HIGHLIGHT,selectforeground=p["SELECT_TEXT"],
                                     highlightbackground=OUTLINE)
                elif isinstance(widget,tk.Menu):
                    widget.configure(background=p["MENU"],foreground=TEXT,activebackground=HIGHLIGHT,
                                     activeforeground=p["SELECT_TEXT"])
                elif isinstance(widget,tk.Scrollbar):
                    widget.configure(background=p["SCROLL"],activebackground=p["SCROLL_HOVER"],
                                     troughcolor=PANEL,highlightbackground=PANEL)
                elif isinstance(widget,tk.Entry):
                    widget.configure(background=INSET,foreground=TEXT,insertbackground=ACCENT,
                                     selectbackground=HIGHLIGHT,selectforeground=p["SELECT_TEXT"])
                elif isinstance(widget,tk.Button):
                    widget.configure(background=BUTTON,foreground=TEXT,activebackground=p["HOVER"],
                                     activeforeground=p["HOVER_TEXT"])
                elif isinstance(widget,tk.Label):
                    if widget is self.cover_label:
                        widget.configure(background=INSET,foreground=MUTED)
                    else:
                        widget.configure(background=INSET if widget.cget("image") else BACKGROUND,foreground=TEXT)
                elif isinstance(widget,(tk.Frame,tk.Canvas,tk.Toplevel)):
                    role=getattr(widget,"_appearance_surface","BACKGROUND")
                    widget.configure(background=p[role])
            except (tk.TclError,TypeError):
                # Native Windows popups may be destroyed or controlled by the OS.
                continue
        self._draw_brand_mark()
        self._draw_accent(self.brand_accent,self.brand_accent.winfo_width(),self.brand_accent.winfo_height())

    def _select_appearance(self,_event=None):
        modes={label:mode for mode,label in appearance_labels().items()}
        self._set_appearance(modes.get(self.appearance_var.get(),"dark"))

    def _set_appearance(self,mode,persist=True):
        mode=normalize_appearance(mode)
        effective=resolve_appearance(mode)
        self.config["appearance"]=mode
        self.appearance_var.set(appearance_labels()[mode])
        if effective!=self._effective_appearance:
            apply_launcher_theme(self.root,effective)
            self._effective_appearance=effective
            self._refresh_theme_widgets()
        if persist:
            try:
                save_config(self.config)
            except OSError as exc:
                messagebox.showerror(APP_NAME,ui(f"外观已切换，但保存偏好失败：\n{exc}", f"Theme changed, but saving the preference failed:\n{exc}"),parent=self.root)
        self._schedule_appearance_watch()

    def _select_language(self, _event=None):
        modes = {label: mode for mode, label in LANGUAGE_OPTIONS.items()}
        mode = modes.get(self.language_var.get(), self.language_pref)
        self._set_language(mode)

    def _set_language(self, mode):
        """Rebuild only the widgets; preserve game settings, selection and order."""
        mode = normalize_language(mode)
        if self.starting or self.downloading or self.checking_updates or self.root.grab_current() is not None:
            self.language_var.set(LANGUAGE_OPTIONS[self.language_pref])
            messagebox.showinfo(APP_NAME, ui("请等待当前操作结束后再切换语言。", "Wait for the current operation to finish before changing language."), parent=self.root)
            return False
        try:
            save_language_preference(mode)
        except (OSError, RuntimeError, ValueError) as exc:
            self.language_var.set(LANGUAGE_OPTIONS[self.language_pref])
            messagebox.showerror(APP_NAME, ui(f"保存语言偏好失败：\n{exc}", f"Unable to save language preference:\n{exc}"), parent=self.root)
            return False
        old = _UI_LANGUAGE
        self.language_pref = mode
        self.language_var.set(LANGUAGE_OPTIONS[mode])
        if select_ui_language(mode, self.settings_path) == old:
            return True
        search = self.search_var.get()
        filter_value = self.list_filter
        full_columns = self._full_columns
        statuses = self._update_statuses
        preset = self._get_preset_key()
        selection = self._selected_keys()
        focus_key = self.key_by_iid.get(self.tree.focus())
        # In-flight cover results from the old widget tree must not update it.
        for name in ("_appearance_watch", "_search_after", "_cover_after", "_cover_resize_after"):
            timer = getattr(self, name, None)
            if timer is not None:
                try:
                    self.root.after_cancel(timer)
                except tk.TclError:
                    pass
            setattr(self, name, None)
        self._cover_generation += 1
        self._cover_key = None
        self._pending_cover = None
        self._cover_data = self._cover_photo = None
        self.item_by_iid.clear()
        self.key_by_iid.clear()
        self.iid_by_key.clear()
        for widget in self.root.winfo_children():
            widget.destroy()
        self._build_ui()
        self._update_statuses = statuses
        self.search_var.set(search)
        self.list_filter = filter_value
        self._refresh_groups()
        self._refresh_tree()
        if full_columns:
            self._toggle_columns()
        self._select_preset_key(preset)
        matching = [iid for iid, key in self.key_by_iid.items() if key in selection]
        if matching:
            self.tree.selection_set(matching)
        focused = self.iid_by_key.get(key_parts(focus_key)) if focus_key else None
        if focused:
            self.tree.focus(focused)
            self.tree.see(focused)
        self._refresh_detail()
        self._schedule_appearance_watch()
        return True

    def _schedule_appearance_watch(self):
        if self._appearance_watch is not None:
            self.root.after_cancel(self._appearance_watch)
            self._appearance_watch=None
        if self.config["appearance"]=="system":
            self._appearance_watch=self.root.after(2200,self._poll_system_appearance)

    def _poll_system_appearance(self):
        self._appearance_watch=None
        if self.config["appearance"]=="system":
            self._set_appearance("system",persist=False)

    # ------------------------------------------------------------- rendering
    def _make_fallback_icons(self):
        self._icon_size=max(25,round(30*self.ui_scale))
    def _row_icon(self,mod):
        key=mod_key(mod)
        if key in self._row_icons:return self._row_icons[key]
        if key in self._fallback_icons:return self._fallback_icons[key]
        size=self._icon_size
        palette=(("#324d57","#b4c9d1"),("#38564c","#bbe0c8"),("#52495a","#dac5df"),
                 ("#4f493c","#e4cf9e"),("#39516a","#c3d2eb"),("#4e4353","#e0bfd1"))
        fill,ink=palette[hashlib.sha256(key.encode("utf-8")).digest()[0]%len(palette)]
        if Image is not None and ImageTk is not None:
            im=Image.new("RGBA",(size*2,size*2))
            d=ImageDraw.Draw(im)
            d.rounded_rectangle((1,1,im.width-2,im.height-2),radius=round(size*.42),fill=fill,outline="#536870",width=2)
            raw=mod["id"]
            words=re.findall(r"[A-Z][a-z]+|[A-Z]+(?=[A-Z]|$)|[a-z]+|[0-9]+",raw)
            initials="".join(w[0].upper() for w in words[:2]) or re.sub("[^A-Za-z0-9]","",raw)[:2].upper() or "M"
            try:
                f=ImageFont.truetype(os.path.join(os.environ.get("WINDIR",r"C:\Windows"),"Fonts","segoeuib.ttf"),round(size*.82))
            except OSError:
                f=ImageFont.load_default()
            d.text((size,size-1),initials,font=f,fill=ink,anchor="mm")
            icon=ImageTk.PhotoImage(im.resize((size,size),getattr(Image,"Resampling",Image).LANCZOS),master=self.root)
        else:
            icon=tk.PhotoImage(master=self.root,width=size,height=size)
            icon.put(fill,to=(2,2,size-2,size-2))
        self._fallback_icons[key]=icon
        return icon

    def _set_row_cover(self,mod,data):
        if not mod or Image is None or ImageTk is None:return
        try:
            with Image.open(io.BytesIO(data)) as img:
                tile=ImageOps.fit(img.convert("RGB"),(self._icon_size,self._icon_size),
                                  method=getattr(Image,"Resampling",Image).LANCZOS)
                photo=ImageTk.PhotoImage(tile,master=self.root)
            self._row_icons[mod_key(mod)]=photo
            iid=self.iid_by_key.get(key_parts(mod_key(mod)))
            if iid and self.tree.exists(iid):self.tree.item(iid,image=photo)
        except (OSError,ValueError,tk.TclError):
            pass

    def _mod_groups(self,mod_id):
        return [name for name,ids in self.config["groups"].items() if mod_id in ids]

    def _dep_issues(self,mod):
        installed={m["id"].casefold() for m in self.mods}
        enabled={i.casefold() for i in enabled_mod_ids(self.selected)}
        absent=[d for d in mod["deps"] if d.casefold() not in installed]
        disabled=[d for d in mod["deps"] if d.casefold() in installed and d.casefold() not in enabled]
        return absent,disabled

    def _has_enabled_issue(self,mod):
        return mod_key(mod) in self.selected and any(self._dep_issues(mod))

    def _row_state(self,mod):
        if self._has_enabled_issue(mod):
            missing,disabled=self._dep_issues(mod)
            return ui("缺少前置", 'Missing deps') if missing else ui("前置未启用", 'Deps disabled')
        if self._update_statuses and mod_key(mod) in self._update_statuses:return ui("待处理更新", 'Update pending')
        return ui("就绪", 'Ready') if mod_key(mod) in self.selected else ui("未启用", 'Disabled')

    def _ordered_group_mods(self):
        by_key={(m["id"].casefold(),m["source"]):m for m in self.mods}
        ordered=[by_key[key_parts(raw)] for raw in self.order if key_parts(raw) in by_key]
        known={mod_key(m) for m in ordered}
        ordered.extend(m for m in self.mods if mod_key(m) not in known)
        if self.current_group is None:return ordered
        ids=set(self.config["groups"].get(self.current_group,[]))
        return [m for m in ordered if m["id"] in ids]

    def _searched_mods(self):
        query=self.search_var.get().strip().casefold()
        mods=self._ordered_group_mods()
        if not query:return mods
        return [m for m in mods if all(word in " ".join((
            translated_name(m,self.config),m["name"],m["id"],m["version"],
            self.config["notes"].get(mod_key(m),"")," ".join(self._mod_groups(m["id"])),
            " ".join(builtin_label(name) for name in self._mod_groups(m["id"])),
            "工坊 Workshop" if m["source"]=="steam_workshop" else "本地 Local",
        )).casefold() for word in query.split())]

    def _visible_mods(self):
        mods=self._searched_mods()
        if self.list_filter=="enabled":return [m for m in mods if mod_key(m) in self.selected]
        if self.list_filter=="disabled":return [m for m in mods if mod_key(m) not in self.selected]
        if self.list_filter=="deps":return [m for m in mods if self._has_enabled_issue(m)]
        if self.list_filter=="updates":return [m for m in mods if mod_key(m) in (self._update_statuses or {})]
        return mods

    def _queue_list_refresh(self,*_args):
        if self._search_after is not None:
            self.root.after_cancel(self._search_after)
        def refresh():
            self._search_after=None
            self._refresh_tree()
        self._search_after=self.root.after(100,refresh)

    def _set_list_filter(self,value):
        self.list_filter=value
        self._refresh_tree()

    def _toggle_columns(self):
        self._full_columns=not self._full_columns
        self.tree.configure(displaycolumns=("sel","ver","source","state","modid","groups","type","note")
                            if self._full_columns else ("sel","ver","source","state","groups"))
        self.columns_button.configure(text=ui("精简列", 'Fewer columns') if self._full_columns else ui("详细列", 'More columns'))

    def _toggle_focused_with_space(self,_event=None):
        mod=self._focused_mod()
        if mod:self._toggle(mod_key(mod))
        return "break"

    def _refresh_groups(self):
        self.group_list.delete(0,"end")
        names=["全部 Mod",*self.config["groups"]]
        self._group_names=names
        mods=getattr(self,"mods",[])
        for index,(name,label) in enumerate(zip(names,distinct_labels(names))):
            count=len(mods) if index==0 else sum(m["id"] in self.config["groups"][name] for m in mods)
            self.group_list.insert("end",("  "+label+"  "+str(count)) if mods else label)
        self.group_list.selection_clear(0,"end")
        if self.current_group not in self.config["groups"]:self.current_group=None
        index = names.index(self.current_group, 1) if self.current_group else 0
        self.group_list.selection_set(index)
        self.group_list.see(index)

    def _refresh_presets(self):
        current=self._get_preset_key()
        names=list(self.config["presets"])
        self._preset_keys=names
        # The saved key, not a translated title, identifies each preset.
        self.preset_combo["values"]=distinct_labels(names)
        if names:
            self._select_preset_key(current if current in names else ("当前已启用" if "当前已启用" in names else names[0]))
        else:
            self.preset_var.set("")

    def _get_preset_key(self):
        index=self.preset_combo.current()
        return self._preset_keys[index] if 0<=index<len(self._preset_keys) else None

    def _select_preset_key(self, name):
        if name in self._preset_keys:
            self.preset_combo.current(self._preset_keys.index(name))


    def _refresh_tree(self):
        selection=set(self._selected_keys())
        focused_key=self.key_by_iid.get(self.tree.focus())
        self.tree.delete(*self.tree.get_children())
        self.item_by_iid.clear()
        self.key_by_iid.clear()
        self.iid_by_key.clear()
        visible=self._visible_mods()
        for index,mod in enumerate(visible):
            key=key_parts(mod_key(mod))
            raw=mod_key(mod)
            iid=f"row{index}"
            tags=["even" if index%2==0 else "odd"]
            if self._has_enabled_issue(mod):tags.append("warning")
            elif mod_key(mod) not in self.selected:tags.append("disabledmod")
            values=("☑" if mod_key(mod) in self.selected else "☐",mod["version"] or "—",
                    ui("工坊", 'Workshop') if mod["source"]=="steam_workshop" else ui("本地", 'Local'),self._row_state(mod),
                    mod["id"],ui("、", ", ").join(builtin_label(name) for name in self._mod_groups(mod["id"])),ui("是", 'Yes') if mod["affects_gameplay"] else "",
                    self.config["notes"].get(raw,"").replace("\n"," "))
            self.tree.insert("","end",iid=iid,text="  "+translated_name(mod,self.config),
                             image=self._row_icon(mod),values=values,tags=tags)
            self.item_by_iid[iid]=mod
            self.key_by_iid[iid]=raw
            self.iid_by_key[key]=iid
            if raw in selection:self.tree.selection_add(iid)
            if raw==focused_key:self.tree.focus(iid)
        if visible and not self.tree.selection():
            first=self.tree.get_children()[0]
            self.tree.selection_set(first);self.tree.focus(first)
        elif self.tree.selection() and not self.tree.focus():
            self.tree.focus(self.tree.selection()[0])
        if self.tree.focus():self.tree.see(self.tree.focus())
        hint=ui(" · 尚未检查更新", ' · Not checked') if self.list_filter=="updates" and self._update_statuses is None else ""
        self.visible_count.configure(text=ui(f"· {len(visible)} 个", f"· {len(visible)} mods")+hint)
        scope=self._searched_mods()
        counts={"all":len(scope),"enabled":sum(mod_key(m) in self.selected for m in scope),
                "disabled":sum(mod_key(m) not in self.selected for m in scope),
                "deps":sum(self._has_enabled_issue(m) for m in scope),
                "updates":sum(mod_key(m) in (self._update_statuses or {}) for m in scope)}
        for value,label in (("all",ui("全部", 'All')),("enabled",ui("已启用", 'Enabled')),("disabled",ui("未启用", 'Disabled')),("deps",ui("缺前置", 'Missing deps')),("updates",ui("更新提醒", 'Updates'))):
            count="—" if value=="updates" and self._update_statuses is None else str(counts[value])
            self._filter_buttons[value].configure(text=f"{label} {count}",
                     style="ActiveFilter.TButton" if self.list_filter==value else "Filter.TButton")
        restricted=bool(self.search_var.get().strip()) or self.list_filter!="all"
        for button in self._order_buttons:button.state(["disabled"] if restricted else ["!disabled"])
        self.order_hint.configure(text=ui("清空搜索并选“全部”后可调整顺序", 'Clear search and select All to reorder') if restricted else ui("按当前分组调整加载顺序", 'Adjust load order in this group'))
        self._update_status()
        self._refresh_detail()

    def _focused_mod(self):
        focused=self.item_by_iid.get(self.tree.focus())
        if focused is not None:return focused
        selection=self.tree.selection()
        return self.item_by_iid.get(selection[0]) if selection else None

    def _refresh_detail(self,_event=None):
        mod=self._focused_mod()
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0","end")
        def section(title,value,tag=None):
            self.detail_text.insert("end",title+"\n","section")
            self.detail_text.insert("end",value+"\n\n",tag or "")
        if mod is None:
            self.detail_title.configure(text=ui("没有选中 Mod", 'No mod selected'))
            self.detail_meta.configure(text="")
            self.detail_health.configure(text="")
            self.detail_text.insert("end",ui("选择一个 Mod 查看封面、描述与依赖。", 'Select a mod to view its cover, description and dependencies.'),"muted")
        else:
            name=translated_name(mod,self.config)
            self.detail_title.configure(text=name)
            source=ui("Steam 工坊", 'Steam Workshop') if mod["source"]=="steam_workshop" else ui("本地", 'Local')
            self.detail_meta.configure(text=f"v{mod['version'].lstrip('v') or '—'}  ·  {source}")
            state=self._row_state(mod)
            self.detail_health.configure(text=("● "+state),style="Warning.TLabel" if self._has_enabled_issue(mod) else
                                         "Healthy.TLabel" if mod_key(mod) in self.selected else "PanelMuted.TLabel")
            section(ui("简介", 'Description'),mod["description"] or ui("此 Mod 的 manifest 未提供说明。", "This mod's manifest has no description."))
            section("Mod ID",mod["id"],"muted")
            if sum(m["id"].casefold() == mod["id"].casefold() for m in self.mods) > 1:
                section(ui("重复来源", 'Duplicate sources'), ui("本地与工坊存在同一 Mod ID；启用此版本时会自动关闭另一版本。"
                        "游戏退出时可能合并同 ID 的记录，管理器会保留选择并在下一次启动前重新写入。"
                        "建议只保留一个安装来源。", 'Local and Workshop copies share this mod ID. Enabling one disables the other. The game may merge their states when quitting; your chosen source is reapplied before the next launch. Keep only one installation source if possible.'), "warn")
            if mod["name"]!=name:section(ui("原名", 'Original name'),mod["name"],"muted")
            section(ui("所属分组", 'Groups'),ui("、", ", ").join(builtin_label(name) for name in self._mod_groups(mod["id"])) or ui("未分组", 'Ungrouped'),"muted")
            if mod["affects_gameplay"]:section(ui("联机提示", 'Multiplayer'),ui("该 Mod 声明会影响玩法。", 'This mod declares that it affects gameplay.'),"warn")
            missing,disabled=self._dep_issues(mod)
            if mod["deps"]:
                lines=[d+(ui("  · 未安装", '  · Not installed') if d in missing else ui("  · 未启用", '  · Disabled') if d in disabled else ui("  · 已启用", '  · Enabled'))
                       for d in mod["deps"]]
                section(ui("前置依赖", 'Dependencies'),"\n".join(lines),"warn" if missing or disabled else None)
            else:section(ui("前置依赖", 'Dependencies'),ui("无声明的前置依赖", 'No declared dependencies'),"muted")
            if self._update_statuses and mod_key(mod) in self._update_statuses:
                section(ui("更新提醒", 'Updates'),localized_status(self._update_statuses[mod_key(mod)]),"warn")
            note=self.config["notes"].get(mod_key(mod))
            if note:section(ui("备注", 'Notes'),note)
        self.detail_text.configure(state="disabled")
        self._request_cover(mod)

    def _request_cover(self, mod: dict | None) -> None:
        key = mod_key(mod) if mod else None
        if key == self._cover_key:
            return
        self._cover_key = key
        self._cover_generation += 1
        self._pending_cover = None
        if self._cover_after is not None:
            self.root.after_cancel(self._cover_after)
            self._cover_after = None

        if mod is None:
            self._show_cover(None, ui("选择 Mod 查看封面", 'Select a mod to view its cover'), "")
            return
        if key in self._cover_cache:
            self._show_cover(self._cover_cache[key])
            return
        self._show_cover(None, ui("正在寻找封面…", 'Looking for cover…'), ui("本地 / 工坊预览", 'Local / Workshop preview'))
        self._pending_cover = (self._cover_generation, key, mod)
        self._queue_cover()

    def _queue_cover(self) -> None:
        if self._pending_cover is not None and not self._cover_active and self._cover_after is None:
            self._cover_after = self.root.after(120, self._load_selected_cover)

    def _load_selected_cover(self) -> None:
        self._cover_after = None
        if self._cover_active or self._pending_cover is None:
            return
        if self.starting:
            self._cover_after = self.root.after(250, self._load_selected_cover)
            return
        generation, key, mod = self._pending_cover
        self._pending_cover = None
        self._cover_active = True

        def done(result, _error):
            self._cover_active = False
            if generation == self._cover_generation and self.root.winfo_exists():
                if len(self._cover_cache) >= 24:
                    self._cover_cache.pop(next(iter(self._cover_cache)))
                self._cover_cache[key] = result
                self._show_cover(result)
            # A later click supersedes any old worker, even if it was slow.
            self._queue_cover()

        self._background(lambda: load_mod_cover(self.game_dir, mod), done, timeout=10)

    def _cover_resized(self,event):
        if not hasattr(self,"detail_health"):return
        width=max(40,event.width-4)
        for label in (self.detail_title,self.detail_meta,self.detail_health,self.cover_source,self.cover_label):
            label.configure(wraplength=width)
        if not self._cover_data or self._cover_render_width==min(width,self._cover_limit[0]):return
        if self._cover_resize_after is not None:self.root.after_cancel(self._cover_resize_after)
        def resize():
            self._cover_resize_after=None
            if self._cover_data:self._show_cover((self._cover_data,self._cover_origin))
        self._cover_resize_after=self.root.after(150,resize)

    def _show_cover(self, result, placeholder=None, caption=""):
        if placeholder is None:
            placeholder=ui("暂无封面", "No cover")
        self.cover_label.configure(image="", text=placeholder, cursor="")
        self._cover_photo=None
        self._cover_data=None
        self.cover_source.configure(text=caption)
        if not result:
            return
        data,origin=result
        try:
            width,height=getattr(self,"_cover_limit",(COVER_WIDTH,COVER_HEIGHT))
            available=self.cover_label.master.winfo_width()
            if available>1:
                width=max(40,min(width,available-4))
            self._cover_render_width=width
            if Image is not None and ImageTk is not None:
                with Image.open(io.BytesIO(data)) as img:
                    pic=ImageOps.contain(img.convert("RGBA"),(width,height),getattr(Image,"Resampling",Image).LANCZOS)
                    self._cover_photo=ImageTk.PhotoImage(pic,master=self.root)
            else:
                photo=tk.PhotoImage(data=base64.b64encode(data))
                factor=max(1,(photo.width()+width-1)//width,(photo.height()+height-1)//height)
                self._cover_photo=photo.subsample(factor,factor) if factor>1 else photo
            self._cover_data=data
            self._cover_origin=origin
            self.cover_label.configure(image=self._cover_photo,text="",cursor="hand2")
            self.cover_source.configure(text=localized_status(origin)+ui(" · 点击放大", ' · Click to enlarge'))
            self._set_row_cover(self._focused_mod(),data)
        except (OSError,ValueError,tk.TclError):
            self.cover_label.configure(text=ui("封面无法读取", 'Unable to read cover'))
            self.cover_source.configure(text="")

    def _open_cover(self, _event=None) -> None:
        if self._cover_data is None:
            return
        mod = self._focused_mod()
        dialog = new_dialog(self.root, (translated_name(mod, self.config) if mod else "Mod") + ui(" · 封面", ' · Cover'))
        try:
            photo = tk.PhotoImage(master=dialog, data=base64.b64encode(self._cover_data))
            width = max(200, min(900, dialog.winfo_screenwidth() - 100))
            height = max(150, min(600, dialog.winfo_screenheight() - 120))
            factor = max(1, (photo.width() + width - 1) // width,
                         (photo.height() + height - 1) // height)
            image = photo.subsample(factor, factor) if factor > 1 else photo
            preview = tk.Label(dialog, image=image, background=INSET, borderwidth=0)
            preview.image = image
            preview.pack(padx=12, pady=(12, 6))
            ttk.Button(dialog, text=ui("关闭", 'Close'), command=dialog.destroy).pack(pady=(0, 12))
            show_dialog(dialog, self.root)
        except tk.TclError:
            dialog.destroy()

    def _edit_annotation(self) -> None:
        mod = self._focused_mod()
        if mod is None:
            messagebox.showinfo(APP_NAME, ui("请先选中一个 Mod。", 'Select a mod first.'), parent=self.root)
            return
        key = mod_key(mod)
        alias = simpledialog.askstring(
            APP_NAME, ui(f"{mod['id']} 的别名（留空清除）：", f"Alias for {mod['id']} (blank to clear):"),
            initialvalue=self.config["aliases"].get(key, ""), parent=self.root,
        )
        if alias is None:
            return
        note = simpledialog.askstring(
            APP_NAME, ui(f"{mod['id']} 的备注（留空清除）：", f"Notes for {mod['id']} (blank to clear):"),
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

    def _update_status(self):
        total=len(self.mods)
        on=sum(mod_key(m) in self.selected for m in self.mods)
        missing=sum(self._has_enabled_issue(m) for m in self.mods)
        multiplayer=sum(mod_key(m) in self.selected and (m["affects_gameplay"] or
                "影响联机（需同步）" in self._mod_groups(m["id"])) for m in self.mods)
        self.status.configure(text=ui(f"已启用 {on} / {total} 个 Mod  ·  settings.save 启动前自动备份", f"Enabled {on} / {total} mods  ·  settings.save is backed up before launch"))
        self.summary_total.configure(text=f"{on} / {total}")
        self.selection_meter.configure(maximum=max(1,total),value=on)
        self.summary_health.configure(text=ui(f"{missing} 个 Mod 前置未满足", f"{missing} mods have unmet dependencies") if missing else ui("● 已启用 Mod 的前置正常", '● Enabled mods have their dependencies'),
                style="Warning.TLabel" if missing else "Healthy.TLabel")
        pending=self._update_statuses
        self.summary_updates.configure(text=ui("更新 · 尚未检查", 'Updates · Not checked') if pending is None else
                (ui(f"● {len(pending)} 个新更新提醒", f"● {len(pending)} new updates") if pending else ui("● 暂无新更新提醒", '● No new updates')),
                style="Warning.TLabel" if pending else "PanelMuted.TLabel")
        if self.checking_updates:self.summary_updates.configure(text=ui("更新 · 正在检查…", 'Checking updates…'),style="PanelMuted.TLabel")
        self.summary_multiplayer.configure(text=ui(f"联机需同步 · {multiplayer} 个已启用", f"Multiplayer sync · {multiplayer} enabled"))

    # -------------------------------------------------------------- handlers
    def _on_group_select(self, _event=None) -> None:
        sel = self.group_list.curselection()
        if not sel:
            return
        names=getattr(self,"_group_names",["全部 Mod",*self.config["groups"]])
        self.current_group=None if sel[0]==0 else names[sel[0]]
        self._refresh_tree()

    def _on_tree_click(self, event) -> str:
        column = self.tree.identify_column(event.x)
        if column != "#1":
            return ""
        iid = self.tree.identify_row(event.y)
        mod = self.item_by_iid.get(iid)
        if not mod:
            return ""
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._toggle(mod_key(mod))
        return "break"

    def _toggle(self, key: str) -> None:
        if key in self.selected:
            self.selected.discard(key)
        else:
            # Loading two DLLs with the same Mod ID can double-patch the
            # game. Enabling one source switches to it instead.
            mid = key_parts(key)[0]
            self.selected = {raw for raw in self.selected if key_parts(raw)[0] != mid}
            self.selected.add(key)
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
            messagebox.showinfo(APP_NAME, ui("请先在右侧选中一个 Mod", 'Select a mod from the list first.'), parent=self.root)
            return
        mod = next((m for m in self.mods if m["id"] == ids[0]), None)
        if not mod:
            return
        current = translated_name(mod, self.config)
        value = simpledialog.askstring(
            APP_NAME, ui(f"「{mod['id']}」的显示名称：", f"Display name for {mod['id']}:"), initialvalue=current, parent=self.root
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
        if self.search_var.get().strip() or self.list_filter!="all":
            messagebox.showinfo(APP_NAME,ui("请清空搜索并选择“全部”后调整加载顺序。", 'Clear search and select All before reordering.'),parent=self.root)
            return
        keys = set(self._selected_keys())
        if not keys:
            messagebox.showinfo(APP_NAME, ui("请先在右侧选中要调整顺序的 Mod", 'Select the mods to reorder first.'), parent=self.root)
            return
        visible = [mod_key(m) for m in self._visible_mods()]
        moved = [key for key in visible if key in keys]
        if not moved:
            return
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
        selected_ids = {key_parts(raw)[0] for raw in self.selected}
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
                    if mod["id"].casefold() not in selected_ids or raw in self.selected:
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
        if messagebox.askyesno(APP_NAME, ui("恢复为游戏 settings.save 当前的加载顺序？", 'Restore the load order currently stored in settings.save?'), parent=self.root):
            self.order = config_order_from_settings(self.settings_path, self.mods)
            self._save_cfg()
            self._refresh_tree()

    def _current_group_name(self) -> str | None:
        if self.current_group is None:
            messagebox.showinfo(APP_NAME, ui("请先选择一个分组（不要选“全部 Mod”）", 'Select a specific group, not All mods.'), parent=self.root)
            return None
        return self.current_group

    # ---------------------------------------------------------------- groups
    def _save_cfg(self) -> None:
        self.config["last_selected"] = sorted(enabled_mod_ids(self.selected))
        self.config["last_selected_keys"] = sorted(self.selected)
        self.config["order"] = list(self.order)
        self.config["translate_enabled"] = bool(self.translate_var.get()) if hasattr(self, "translate_var") else bool(self.config.get("translate_enabled", False))
        save_config(self.config)

    def _new_group(self) -> None:
        name = simpledialog.askstring(APP_NAME, ui("新分组名称：", 'New group name:'), parent=self.root)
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
        new_name = simpledialog.askstring(APP_NAME, ui("重命名为：", 'Rename to:'), initialvalue=name, parent=self.root)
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
        if messagebox.askyesno(APP_NAME, ui(f"删除分组「{name}」？（不会删除 Mod 本身）", f"Delete group {name!r}? (The mods themselves will not be deleted.)"), parent=self.root):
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
        self.selected.update(resolve_enabled_keys(self.mods, ids, self.selected))
        self._save_cfg()
        self._refresh_tree()

    def _deselect_group(self) -> None:
        ids = {mid.casefold() for mid in self._group_ids()}
        self.selected = {key for key in self.selected if key_parts(key)[0] not in ids}
        self._save_cfg()
        self._refresh_tree()

    def _choose_target_group(self, ids: list[str]) -> str | None:
        """Pick a destination without changing the group filtering the mod list."""
        groups = self.config["groups"]
        names = list(groups)
        # Use the same display labels as the sidebar, but never offer its All filter.
        labels = distinct_labels(["全部 Mod", *names])[1:]
        selected = set(ids)
        counts = [len(selected.difference(groups[name])) for name in names]
        dialog = new_dialog(self.root, ui("加入分组", "Add to group"))
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        prompt = ui(f"已选中 {len(ids)} 个 Mod，请选择目标分组。",
                    f"Choose a group for the selected mods ({len(ids)}).")
        if not names:
            prompt = ui("还没有分组，点击「新建并加入…」即可创建。", "No groups yet. Choose Create and add… to start.")
        ttk.Label(body, text=prompt).pack(anchor="w")
        area = ttk.Frame(body)
        area.pack(fill="both", expand=True, pady=(10, 12))
        table = ttk.Treeview(area, show="headings", columns=("group", "count"),
                             selectmode="browse", height=min(8, max(1, len(names))))
        table.heading("group", text=ui("目标分组", "Group"), anchor="w")
        table.heading("count", text=ui("将新增", "To add"))
        table.column("group", width=round(260 * self.ui_scale), minwidth=120)
        table.column("count", width=round(125 * self.ui_scale), anchor="center", stretch=False)
        scroll = ttk.Scrollbar(area, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        if len(names) > 8:
            scroll.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        for index, (label, count) in enumerate(zip(labels, counts)):
            table.insert("", "end", iid=str(index),
                         values=(label, count or ui("已全部加入", "Already added")))

        result = None

        def pick_index():
            rows = table.selection()
            return int(rows[0]) if rows else None

        def accept(_event=None):
            nonlocal result
            index = pick_index()
            if index is not None and counts[index]:
                result = names[index]
                dialog.destroy()

        def create():
            nonlocal result
            name = simpledialog.askstring(ui("新建并加入", "Create and add"),
                                          ui("新分组名称：", "New group name:"), parent=dialog)
            if not name or not name.strip():
                return
            name = name.strip()
            if name in groups or name in ("全部 Mod", "All mods"):
                messagebox.showinfo(APP_NAME, ui("名称已被使用，请换一个分组名。",
                                                "This name is already in use. Choose another."), parent=dialog)
                return
            result = name
            dialog.destroy()

        controls = ttk.Frame(body)
        controls.pack(fill="x")
        new = ttk.Button(controls, text=ui("新建并加入…", "Create and add…"), command=create)
        new.pack(side="left")
        add = ttk.Button(controls, text=ui("加入", "Add"), style="Primary.TButton", command=accept)
        add.pack(side="right")
        ttk.Button(controls, text=ui("取消", "Cancel"), command=dialog.destroy).pack(side="right", padx=8)

        def update_button(_event=None):
            index = pick_index()
            add.state(["!disabled"] if index is not None and counts[index] else ["disabled"])

        table.bind("<<TreeviewSelect>>", update_button)
        table.bind("<Return>", accept)
        table.bind("<Double-1>", lambda event: accept() if table.identify_row(event.y) else None)
        first = next((str(i) for i, count in enumerate(counts) if count), None)
        if first is not None:
            table.selection_set(first)
            table.focus(first)
            table.see(first)
        update_button()
        show_dialog(dialog, self.root, modal=True, focus=table if first is not None else new)
        self.root.wait_window(dialog)
        return result

    def _add_to_group(self) -> None:
        # Snapshot highlighted rows, not the checkboxes that control game startup.
        ids = self._selected_mod_ids()
        if not ids:
            messagebox.showinfo(APP_NAME, ui("请先点击 Mod 名称选中一行，按住 Ctrl 可多选。",
                                            "Select mod rows first. Hold Ctrl to select several."), parent=self.root)
            return
        name = self._choose_target_group(ids)
        if not name:
            return
        groups = self.config["groups"]
        previous = groups.get(name)
        existing = set(previous or [])
        added = [mid for mid in ids if mid not in existing]
        if not added:
            return
        groups[name] = (previous or []) + added
        try:
            self._save_cfg()
        except OSError as exc:
            if previous is None:
                del groups[name]
            else:
                groups[name] = previous
            messagebox.showerror(APP_NAME, ui(f"无法保存分组。\n{exc}", f"Unable to save the group.\n{exc}"), parent=self.root)
            return
        self._refresh_groups()
        self._refresh_tree()
        names = ["全部 Mod", *groups]
        label = distinct_labels(names)[names.index(name, 1)]
        noun = "mod" if len(added) == 1 else "mods"
        self.status.configure(text=ui(f"已将 {len(added)} 个 Mod 加入「{label}」",
                                      f"Added {len(added)} {noun} to {label}."))

    def _remove_from_group(self) -> None:
        name = self._current_group_name()
        if not name:
            return
        ids = set(self._selected_mod_ids())
        group = self.config["groups"].get(name, [])
        self.config["groups"][name] = [i for i in group if i not in ids]
        self._save_cfg()
        self._refresh_groups()
        self._refresh_tree()

    # --------------------------------------------------------------- presets
    def _selected_order(self) -> list[str]:
        return [key for key in self.order if key in self.selected]

    def _copy_preset_code(self) -> None:
        name = simpledialog.askstring(APP_NAME, ui("分享预设的名称：", 'Name for the shared preset:'), initialvalue=ui("共享预设", 'Shared preset'), parent=self.root)
        if name is None:
            return
        name = name.strip()
        if not 0 < len(name) <= 80:
            messagebox.showerror(APP_NAME, ui("名称需要 1–80 个字符。", 'The name must be 1–80 characters.'), parent=self.root)
            return
        order = self._selected_order()
        try:
            code = encode_preset(name, order, preset_workshop_items(self.mods, order))
        except ValueError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        messagebox.showinfo(APP_NAME, ui(f"已复制「{name}」的分享码（{len(order)} 条）。", f"Copied share code for {name!r} ({len(order)} mods)."), parent=self.root)

    def _import_preset_code(self) -> None:
        code = simpledialog.askstring(APP_NAME, ui("粘贴 STS2P1 分享码：", 'Paste an STS2P1 share code:'), parent=self.root)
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
        self._select_preset_key(unique_name)
        self._apply_preset()

    def _apply_preset(self) -> None:
        name = self._get_preset_key()
        preset = self.config["presets"].get(name)
        if not preset:
            return
        missing = []
        if "order" in preset:
            matched, missing = match_shared_order(preset["order"], self.mods)
            self.selected = resolve_enabled_keys(self.mods, matched)
            matched_keys = set(matched)
            self.order = matched + [key for key in self.order if key not in matched_keys]
        else:
            self.selected = resolve_enabled_keys(self.mods, preset.get("enabled", []), self.selected)
        self._save_cfg()
        self._refresh_tree()
        if missing:
            self._show_missing_mods(name, preset.get("workshop", {}), missing)
        else:
            messagebox.showinfo(APP_NAME, ui(f"已应用预设「{name}」。点「启动 Mod 版」才会写入游戏设置。", f"Applied preset {name!r}. Game settings are written only when you select Play with mods."), parent=self.root)

    def _save_preset(self, name: str | None = None, overwrite: bool = True) -> None:
        if name is None:
            name = self._get_preset_key()
        if not name:
            self._new_preset()
            return
        if name in self.config["presets"] and not overwrite:
            messagebox.showinfo(APP_NAME, ui("预设名已存在，请换一个名字", 'A preset with that name already exists. Choose another name.'), parent=self.root)
            return
        order = self._selected_order()
        self.config["presets"][name] = {
            "enabled": sorted(enabled_mod_ids(self.selected)), "order": order,
            "workshop": preset_workshop_items(self.mods, order), "note": "",
        }
        self._save_cfg()
        self._refresh_presets()
        self._select_preset_key(name)

    def _new_preset(self) -> None:
        name = simpledialog.askstring(APP_NAME, ui("预设名称（保存当前勾选状态）：", 'Preset name (save current selection):'), parent=self.root)
        if name and name.strip():
            self._save_preset(name.strip(), overwrite=False)

    def _delete_preset(self) -> None:
        name = self._get_preset_key()
        if name in self.config["presets"] and messagebox.askyesno(APP_NAME, ui(f"删除预设「{name}」？", f"Delete preset {name!r}?"), parent=self.root):
            self.config["presets"].pop(name, None)
            self._save_cfg()
            self._refresh_presets()

    # --------------------------------------------------------------- actions
    def _select_all(self) -> None:
        self.selected = resolve_enabled_keys(self.mods, {m["id"] for m in self.mods}, self.selected)
        self._save_cfg()
        self._refresh_tree()

    def _deselect_all(self) -> None:
        self.selected.clear()
        self._save_cfg()
        self._refresh_tree()

    def _reload_all(self) -> None:
        self.mods = scan_mods(self.game_dir, self.steamapps)
        self._cover_cache.clear()
        self._row_icons.clear()
        self._fallback_icons.clear()
        self._update_statuses=None
        self._cover_key = ""
        self.selected = resolve_enabled_keys(self.mods, self.selected)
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
            messagebox.showinfo(APP_NAME, ui("请用包含 EXE 的工坊包设置 Steam 启动入口。", 'Use the Workshop package with the included EXE to configure Steam.'), parent=self.root)
            return
        option = f'"{exe}" --steam-entry %command%'
        dialog = new_dialog(self.root, ui("Steam 启动入口", 'Steam setup'))
        ttk.Label(dialog, text=ui("在 Steam 库打开游戏的「属性 → 通用」，把下方内容粘贴到「启动选项」。", 'Open the game in Steam Library → Properties → General and paste the command below into Launch Options.'),
                  wraplength=580).pack(anchor="w", padx=12, pady=(12, 6))
        entry = ttk.Entry(dialog, width=80)
        entry.insert(0, option)
        entry.state(["readonly"])
        entry.pack(fill="x", padx=12)
        status = tk.StringVar(dialog)

        def copy_option():
            self.root.clipboard_clear()
            self.root.clipboard_append(option)
            status.set(ui("启动选项已复制。", 'Launch option copied.'))

        buttons = ttk.Frame(dialog, padding=10)
        buttons.pack(fill="x")
        ttk.Button(buttons, text=ui("复制启动选项", 'Copy launch option'), command=copy_option).pack(side="left")
        ttk.Label(buttons, textvariable=status).pack(side="left", padx=8)
        ttk.Button(buttons, text=ui("关闭", 'Close'), command=dialog.destroy).pack(side="right")
        show_dialog(dialog, self.root)

    def _show_display_settings(self) -> None:
        path = os.path.join(game_profile_root(), DISPLAY_PREF_NAME)
        data = read_json(path)
        saved = data.get("monitor_id", "") if isinstance(data, dict) else ""
        if not isinstance(saved, str):
            saved = ""
        try:
            displays = [("", ui("跟随游戏设置", 'Follow game settings')), *connected_displays()]
        except OSError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            return

        saved_index = next((i for i, (identity, _) in enumerate(displays) if identity.casefold() == saved.casefold()), None)
        if saved_index is None:
            saved_index = len(displays)
            displays.append((saved, ui("已选显示器未连接，下次使用主屏", 'Selected monitor disconnected; using the primary monitor next launch')))

        dialog = new_dialog(self.root, ui("游戏显示器", 'Monitor'))
        content = ttk.Frame(dialog, padding=14)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text=ui("伴随 Mod 启用时，下次启动会使用所选显示器，"
                  "并在全屏及游戏内切屏后校验实际窗口尺寸。"
                  "如果显示器断开，会临时使用主屏。", 'When the companion is enabled, the next launch uses the selected monitor and validates window bounds in fullscreen and after in-game monitor changes. If disconnected, the primary monitor is used temporarily.'), wraplength=430).pack(anchor="w")
        picker = ttk.Combobox(content, state="readonly", values=[label for _, label in displays], width=42)
        picker.current(saved_index)
        picker.pack(fill="x", pady=10)

        def save():
            try:
                write_json(path, {"monitor_id": displays[picker.current()][0]})
            except OSError as exc:
                messagebox.showerror(APP_NAME, ui(f"保存显示器设置失败。\n{exc}", f"Unable to save monitor preference.\n{exc}"), parent=dialog)
                return
            dialog.destroy()

        ttk.Button(content, text=ui("保存", 'Save'), command=save).pack(side="right")
        ttk.Button(content, text=ui("取消", 'Cancel'), command=dialog.destroy).pack(side="right", padx=6)
        show_dialog(dialog, self.root, modal=True, focus=picker)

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
                value, error = None, ui("Steam 暂未响应。可以稍后刷新或重试。", 'Steam did not respond in time. Refresh or retry later.')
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
        dialog = new_dialog(self.root, ui(f"预设缺少 {len(missing)} 个 Mod", f"Preset is missing {len(missing)} mods"))
        ttk.Label(dialog, text=ui("已应用本机已有的 Mod。选择带工坊编号的缺项，让 Steam 订阅并下载。", 'Installed mods have been applied. Select missing items with Workshop IDs for Steam to subscribe and download.'),
                  wraplength=640).pack(anchor="w", padx=10, pady=(10, 4))
        list_frame = ttk.Frame(dialog)
        list_frame.pack(fill="both", expand=True, padx=10)
        table = ttk.Treeview(list_frame, show="headings", columns=("name", "id", "status"), height=10,
                             selectmode="extended")
        for column, title, width in (("name", ui("缺少的 Mod", 'Missing mod'), 280), ("id", ui("工坊编号", 'Workshop ID'), 105), ("status", ui("状态", 'Status'), 235)):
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
            status = ui("可从 Steam 工坊下载", 'Available on Workshop') if item else ui("需要原 Mod 包或带编号的分享码", 'Original package or code with Workshop ID required')
            table.insert("", "end", iid=row, values=(title, item or "", status))
            if item is not None:
                available[row] = item
        status = tk.StringVar(dialog, ui("按住 Ctrl 可多选。Steam 下载完成后可重新扫描并应用预设。", 'Hold Ctrl to select several. After Steam finishes downloading, rescan and apply the preset.'))
        ttk.Label(dialog, textvariable=status, wraplength=610).pack(anchor="w", padx=10, pady=5)
        controls = ttk.Frame(dialog, padding=(10, 0, 10, 10))
        controls.pack(fill="x")

        def dispatch(all_items: bool):
            rows = list(available) if all_items else [row for row in table.selection() if row in available]
            if not rows:
                status.set(ui("请选中可下载的 Mod。按住 Ctrl 可多选。", 'Select downloadable mods. Hold Ctrl to select several.'))
                return
            status.set(ui("正在校验工坊条目并联系 Steam…", 'Checking Workshop items and contacting Steam…'))
            download_selected.state(["disabled"])
            download_all.state(["disabled"])
            refresh.state(["disabled"])

            def complete(results, error):
                if not dialog.winfo_exists():
                    return
                status.set(error or ui("请求已处理。Steam 下载完成后可重新扫描。", 'Request processed. Rescan when Steam finishes downloading.'))
                for row in rows:
                    item = available[row]
                    table.set(row, "status", results.get(item, (False, ui("未提交", 'Not submitted')))[1])
                for button in (download_selected, download_all, refresh):
                    button.state(["!disabled"])

            self._download_workshop([available[row] for row in rows], True, complete)

        def reapply():
            dialog.destroy()
            self._reload_all()
            self._select_preset_key(name)
            self._apply_preset()

        download_all = ttk.Button(controls, text=ui("下载全部工坊缺项", 'Download all missing'), command=lambda: dispatch(True))
        download_selected = ttk.Button(controls, text=ui("下载所选", 'Download selected'), command=lambda: dispatch(False))
        refresh = ttk.Button(controls, text=ui("重新扫描并应用", 'Rescan & apply'), command=reapply)
        for button in (download_all, download_selected, refresh):
            button.pack(side="left", padx=(0, 4))
        if not available or self.downloading:
            download_all.state(["disabled"])
            download_selected.state(["disabled"])
        ttk.Button(controls, text=ui("关闭", 'Close'), command=dialog.destroy).pack(side="right")
        show_dialog(dialog, self.root, modal=True, focus=table)

    def _set_auto_notices(self) -> None:
        self.config["auto_update_notices"] = bool(self.notice_var.get())
        save_config(self.config)

    def _check_updates(self, automatic: bool = False) -> None:
        if self.checking_updates or (automatic and not self.notice_var.get()):
            return
        self.checking_updates = True
        self._update_status()

        def scan():
            mods = scan_mods(self.game_dir, self.steamapps)
            return mods, mod_snapshot(mods), workshop_cache(self.steamapps)

        def scanned(result, error):
            if error:
                self.checking_updates = False
                self._update_status()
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
            self._update_statuses={notice["key"]:notice["status"] for notice in notices}
            self._refresh_tree()
            if automatic and (self.starting or self.root.grab_current() is not None):
                return
            if notices and (not automatic or self.notice_var.get()):
                self._show_update_notices(notices)
            elif not automatic:
                messagebox.showinfo(APP_NAME, ui("没有新的 Mod 更新提醒。", 'There are no new mod updates.'), parent=self.root)

        self._background(scan, scanned)

    def _ack_updates(self, notices: list[dict]) -> None:
        before = self.config["noticed_mods"]
        acknowledged = self.config["acknowledged_workshop_updates"]
        for notice in notices:
            if notice["local"] is not None:
                before[notice["key"]] = notice["local"]
            if notice["item"] is not None:
                acknowledged[str(notice["item"])] = notice["token"]
            if self._update_statuses is not None:
                self._update_statuses.pop(notice["key"],None)
        save_config(self.config)
        self._refresh_tree()

    def _show_update_notices(self, notices: list[dict]) -> None:
        if self.root.grab_current() is not None:
            # An async update scan must not hide or steal a player's open dialog.
            self.root.after(250, lambda: self._show_update_notices(notices))
            return
        dialog = new_dialog(self.root, ui(f"发现 {len(notices)} 个 Mod 更新", f"{len(notices)} mod updates found"))
        log = ScrolledText(dialog, width=72, height=min(14, max(4, len(notices) + 1)), wrap="word")
        log.pack(fill="both", expand=True, padx=10, pady=10)
        log.insert("1.0", "\n".join(f"{n['name']} · {localized_status(n['status'])}" for n in notices))
        log.configure(state="disabled")
        status = tk.StringVar(dialog, ui("已下载的更新会在下次进游戏时生效。", 'Downloaded updates take effect next time the game starts.'))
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
            status.set(ui("正在联系 Steam…", 'Contacting Steam…'))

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
            (ui("立即更新工坊项", 'Update Workshop items'), update), (ui("我知道了", 'Got it'), acknowledge),
            (ui("下次提醒", 'Remind later'), dialog.destroy), (ui("关闭自动提醒", 'Disable alerts'), turn_off),
        ):
            button = ttk.Button(controls, text=text, command=command)
            button.pack(side="left", padx=(0, 5))
            buttons.append(button)
        if not actionable or self.downloading:
            buttons[0].state(["disabled"])
        show_dialog(dialog, self.root, modal=True, focus=buttons[1])

    def _show_launch_changes(self) -> None:
        baseline = self.config.get("last_launch_mods")
        if baseline is None:
            messagebox.showinfo(APP_NAME, ui("首次启动 Mod 版后会建立本地对比基准。", 'A local comparison baseline is recorded after the first modded launch.'), parent=self.root)
            return
        current = mod_snapshot(scan_mods(self.game_dir, self.steamapps))
        lines = snapshot_changes(baseline, current) or [ui("没有检测到本地 Mod 文件变动。", 'No local mod file changes detected.')]
        dialog = new_dialog(self.root, ui("启动变更日志", 'Launch changelog'))
        log = ScrolledText(dialog, width=72, height=18, wrap="word")
        log.pack(fill="both", expand=True, padx=10, pady=10)
        log.insert("end", ui(f"自上次启动（{self.config.get('last_launch_time', '时间未知')}）以来\n", f"Since the previous launch ({self.config.get('last_launch_time', 'unknown time')})\n"))
        log.insert("end", "\n".join(lines))
        last_changes = self.config.get("last_launch_changes", [])
        if last_changes:
            log.insert("end", ui("\n\n上次启动时记录的变更\n", '\n\nChanges recorded at the previous launch\n') + "\n".join(localized_status(line) for line in last_changes))
        log.configure(state="disabled")
        ttk.Button(dialog, text=ui("关闭", 'Close'), command=dialog.destroy).pack(pady=(0, 10))
        show_dialog(dialog, self.root)

    def _do_launch(self, vanilla: bool) -> None:
        if self.starting:
            return
        enabled = set() if vanilla else set(self.selected)
        try:
            if is_game_running():
                raise RuntimeError(ui("游戏仍在运行，请完全退出后重试。", 'The game is still running. Fully quit it, then retry.'))
            warnings = dependency_warnings(self.mods, enabled)
            if warnings:
                summary = "\n".join(warnings[:12])
                if len(warnings) > 12:
                    summary += ui(f"\n另有 {len(warnings) - 12} 个前置问题。", f"\nAnd {len(warnings) - 12} more dependency issues.")
                if not messagebox.askokcancel(
                    ui("前置依赖未满足", 'Missing dependencies'), ui(f"{summary}\n\n仍要写入并启动吗？", f"{summary}\n\nWrite settings and launch anyway?"),
                    default="cancel", icon="warning", parent=self.root,
                ):
                    return
            if is_game_running():
                raise RuntimeError(ui("游戏仍在运行，请完全退出后重试。", 'The game is still running. Fully quit it, then retry.'))
            backup, on_count, total = apply_settings(
                self.settings_path, self.mods, enabled, vanilla, order=self.order
            )
        except Exception as exc:  # noqa: BLE001 - show any failure to the user
            messagebox.showerror(APP_NAME, ui(f"写入 settings.save 失败：\n{exc}", f"Unable to write settings.save:\n{exc}"), parent=self.root)
            return
        self.config["last_selected"] = sorted(enabled_mod_ids(enabled))
        self.config["last_selected_keys"] = sorted(enabled)
        try:
            save_config(self.config)
        except OSError as exc:
            messagebox.showerror(APP_NAME, ui(f"游戏设置已写入，但启动器配置保存失败。\n备份：{backup}\n{exc}", f"Game settings were saved, but launcher configuration could not be saved.\nBackup: {backup}\n{exc}"), parent=self.root)
            return
        label = ui("原版（全部 Mod 关闭）", 'Vanilla (all mods disabled)') if vanilla else ui(f"Mod 版（{on_count}/{total} 个启用）", f"Modded ({on_count}/{total} enabled)")
        if self.from_game and self.from_steam_session:
            messagebox.showinfo(APP_NAME, ui(f"已写入 {label}\n备份：{backup}\n"
                                "关闭此窗口后，Steam 会释放之前的游戏。请从 Steam 再点「开始游戏」。", f"Saved {label}\nBackup: {backup}\nClose this window to release the previous Steam game session, then click Play in Steam again."),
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
            messagebox.showerror(APP_NAME, ui(f"游戏设置已写入。启动失败：{exc}\n备份：{backup}", f"Game settings were saved, but launch failed: {exc}\nBackup: {backup}"), parent=self.root)
            return
        self.starting = True
        self.status.configure(text=ui(f"已写入 {label}。正在等游戏进程启动…", f"Saved {label}. Waiting for the game to start…"))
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
                    self.status.configure(text=ui(f"已启动 {label}。备份：{backup}", f"Started {label}. Backup: {backup}"))
                return
            if not failure and process is None and time.monotonic() - started < 25:
                self.root.after(400, verify)
                return
            self.starting = False
            self._clear_handoff()
            detail = failure or ui("Steam 尚未拉起游戏，请查看客户端的提示。", 'Steam has not started the game. Check the client for messages.')
            messagebox.showinfo(APP_NAME, ui(f"游戏设置已写入。{detail}\n备份：{backup}", f"Game settings were saved. {detail}\nBackup: {backup}"), parent=self.root)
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
            messagebox.showerror(APP_NAME, ui(f"游戏已启动，但保存变更日志失败。\n{exc}", f"The game started, but saving the changelog failed.\n{exc}"), parent=self.root)

    def _launch_modded(self) -> None:
        self._do_launch(vanilla=False)

    def _launch_vanilla(self) -> None:
        self._do_launch(vanilla=True)


def wait_for_pid_exit(pid: int, timeout: float = 30.0) -> None:
    if not 0 < pid <= 0xFFFFFFFF:
        raise ValueError(ui("进程 ID 无效。", 'Invalid process ID.'))
    handle = KERNEL32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: the PID has already exited
            return
        raise ctypes.WinError(error)
    try:
        result = KERNEL32.WaitForSingleObject(handle, round(timeout * 1000))
        if result == 0x00000102:  # WAIT_TIMEOUT
            raise RuntimeError(ui("等候游戏退出超时。请完全退出游戏，再打开启动器。", 'Timed out waiting for the game to exit. Fully quit it before opening the manager.'))
        if result != 0:  # WAIT_OBJECT_0
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        KERNEL32.CloseHandle(handle)


def main() -> int:
    try:
        # Even startup errors follow the user's language when possible.
        try:
            language_settings = find_settings_file()
        except (OSError, RuntimeError, ValueError):
            language_settings = None
        select_ui_language(read_language_preference(), language_settings)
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
                if messagebox.askokcancel(APP_NAME, ui("游戏还未生成 settings.save。先打开游戏生成设置吗？", 'The game has not created settings.save yet. Start it to create settings?'),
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
        messagebox.showerror(APP_NAME, ui(f"启动器初始化失败：\n{exc}", f"Launcher initialization failed:\n{exc}"), parent=root)
        root.destroy()
        return 1
    root = tk.Tk()
    try:
        LauncherApp(root, steam_command, from_game=args.wait_for_pid is not None)
    except Exception as exc:  # noqa: BLE001
        messagebox.showerror(APP_NAME, ui(f"启动器初始化失败：\n{exc}", f"Launcher initialization failed:\n{exc}"), parent=root)
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
