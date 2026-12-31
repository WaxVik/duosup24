# -*- coding: utf-8 -*-
"""
DuoSup — Telegram-бот сообщества HuBBlox (Blox Fruits).
Версия 3.0 — полностью переписанный код.

Переменные Railway: BOT_TOKEN, DATABASE_URL (обязательные),
CREATOR_ID, CREATOR_USERNAME, TOPIC_* (необязательные).
Структура базы совместима с прежней версией — данные сохраняются.

Автосток, несколько аккаунтов Parse.bot (необязательно): STOCK_API_URL / STOCK_API_KEY — аккаунт 1,
STOCK_API_URL_2 / STOCK_API_KEY_2 … STOCK_API_URL_5 / STOCK_API_KEY_5 — запасные.
Когда на аккаунте кончаются кредиты, бот сам переходит на следующий (по кругу) и пишет создателю в ЛС.
ERROR_TTL_SECONDS (по умолчанию 15) — через сколько секунд исчезают ошибки в основном чате.

Как редактировать тексты: в сообщениях и кнопках ({N}) — Premium Emoji по номеру
из словаря PREMIUM_EMOJI. ({1.3.12_2}) — несколько эмодзи: "." = без пробела,
"_" = один пробел. Форматирование пишется обычным HTML: <b> <i> <u> <blockquote>.
"""
import asyncio
import html
import logging
import os
import random
import difflib
import re
import secrets
import string
import time as _time
from collections import deque, Counter
from datetime import datetime, timedelta, timezone

import asyncpg
from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
import game_data as GD  # данные мини-игр (рядом с app.py)
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    WebAppInfo,
    MenuButtonWebApp,
    BotCommand,
    CallbackQuery,
    ChatMemberUpdated,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    PollAnswer,
    ReplyKeyboardMarkup,
)

LOG = logging.getLogger("duosup")
BOT_VERSION = "3.39.7"

# ============================ НАСТРОЙКИ ============================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()


def env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"Переменная {name} должна быть целым числом") from exc


CREATOR_ID = env_int("CREATOR_ID", 7675985792)
CREATOR_USERNAME = os.getenv("CREATOR_USERNAME", "WaxVik0").lstrip("@").strip()

# Номера тем (message_thread_id). 0 или 1 = общая тема без thread.
TOPICS = {
    # ---- основной чат HuBBlox ----
    "welcome": env_int("TOPIC_WELCOME", 1),            # Добро пожаловать (верификация)
    "chat": env_int("TOPIC_CHAT", 7),                  # Чат: здесь работают варны/баны/разбаны
    "buysell": env_int("TOPIC_BUYSELL", 146395),        # Купля-продажа: те же функции, что и в «Чат»
    "rules": env_int("TOPIC_RULES", 6),                # Правила
    "announce": env_int("TOPIC_ANNOUNCE", 16),         # Оповещения (смена правил и т.п.)
    "modlist_main": env_int("TOPIC_MODLIST_MAIN", 27), # Администрация (состав)
    "trades": env_int("TOPIC_TRADES", 8),
    "raids": env_int("TOPIC_RAIDS", 17),
    "sea_events": env_int("TOPIC_SEA_EVENTS", 1232),
    "trials": env_int("TOPIC_TRIALS", 1762),
    "stock": env_int("TOPIC_STOCK", 1233),             # Стоки 24/7
    # ---- админ-чат ----
    "mod_chat": env_int("TOPIC_MOD_CHAT", 5),          # Чат админов (команды модерации)
    "modlog": env_int("TOPIC_MODLOG", 8),              # Состав админ + эскалации
    "appeals": env_int("TOPIC_APPEALS", 7),            # Апелляции
    "questions": env_int("TOPIC_QUESTIONS", 13),       # Вопрос ответ
    "reports": env_int("TOPIC_REPORTS", 6),            # только репорты участников
    "redact": env_int("TOPIC_REDACT", 0),              # Редакт (только создатель): ID темы, 0 = общий чат
    "search": env_int("TOPIC_SEARCH", env_int("TOPIC_MOD_CHAT", 5)),  # заявки в администрацию
    "events": env_int("TOPIC_EVENTS", 94648),          # Ивенты (Рип Индра, Король теста и т.д.)
    "warn_log": env_int("TOPIC_WARN_LOG", 10),         # Варны: выдача варнов и банов
    "unwarn_log": env_int("TOPIC_UNWARN_LOG", 11),     # Снятие варнов и банов (в т.ч. по таймеру)
    "bans": env_int("TOPIC_BANS", 12),                 # Bans/unbans
    "admins2": env_int("TOPIC_ADMINS2", 124),          # Администрация 2.0: состав, запросы на тег
    "stats": env_int("TOPIC_STATS", 9),                # статистика HuBBlox
}

LINKS = {
    "trades": "https://t.me/hubblox/8",
    "raids": "https://t.me/hubblox/17",
    "sea": "https://t.me/hubblox/1232",
    "contact": "https://t.me/duosup_bot",
    "chat": "https://t.me/hubblox",
    "stock": "https://t.me/hubblox/1233",
    "events": "https://t.me/hubblox/94648",
}

MSK = timezone(timedelta(hours=3))
SEP = "•—-—-—-<\u2060✧>-—-—-—•".replace("<", "&lt;").replace(">", "&gt;")
MAX_REASON = 500
MAX_WARNS = 4
APPEAL_WARN_HOURS = 24

# ========================== PREMIUM EMOJI ==========================
# Номер -> ID премиум-эмодзи (из твоего списка).
PREMIUM_EMOJI: dict[int, str] = {
    1: "5368540868951161541", 2: "5375490808935910925", 3: "5377618883626702636",
    4: "5377503327531601899", 5: "5377844588453073647", 6: "5375173844644433295",
    7: "5377524755123439542", 8: "5447644880824181073", 9: "6071317996704370355",
    10: "5334882760735598374", 11: "5269539162654010758", 12: "5375107603363829951",
    13: "5377782964262307848", 14: "5210952531676504517", 15: "5260293700088511294",
    16: "5240241223632954241", 17: "5253742260054409879", 18: "5377752727692544013",
    19: "5274099962655816924", 20: "5206607081334906820", 21: "5341715473882955310",
    22: "5449683594425410231", 23: "5264919878082509254", 24: "5879841310902324730",
    25: "5397782960512444700", 26: "5271604874419647061", 27: "5445267414562389170",
    28: "5438496463044752972", 29: "5217822164362739968", 30: "5325547803936572038",
    31: "5377756253860693612", 32: "5377656524720083736", 33: "5463258057607760727",
    34: "5416117059207572332", 35: "5377641419320102438", 36: "5377738412566548230",
    37: "5420323339723881652", 38: "5406745015365943482", 39: "5188217332748527444",
    40: "5400250414929041085", 41: "5377304659524357459", 42: "5377653767351079538",
    43: "5377754123556914479", 44: "5413843793147373433", 45: "5357080225463149588",
    46: "5436113877181941026", 47: "5271660086224270191", 48: "5271984412089690485",
    49: "5273980249032405225", 50: "5274178831140301085", 51: "5271495318393889259",
    52: "5272003571938794249", 53: "5274053607073819857", 54: "5274246975091417030",
    55: "5273728031372914774", 56: "5271808786581991719", 57: "5273844996217285360",
    58: "5274109639217163111", 59: "5408935401442267103", 60: "5443038326535759644",
    61: "5433825729060018456", 62: "5416081784641168838", 63: "4949575790002963745",
    64: "5413879192267805083", 65: "5350793372594382678", 66: "5348089965559458267",
    67: "5348136325436451221", 68: "5350657479829141382", 69: "5350770579202944020",
    70: "5350668754118292190", 71: "5350725881478293775", 72: "5350488305362315240",
    73: "5282843764451195532",
    74: "5278702045883292456",  # 🛍
    75: "5427168083074628963",  # 💎
    76: "5411225014148014586",  # 🔴 (для «Истёк»)
    77: "5337080053119336309",  # 👍 заявки
    78: "5334544901428229844",  # ℹ️
    79: "5222444124698853913",  # 🔖
    80: "5332637016825805678",  # 🐬 морские ивенты
    81: "5316811711607484231",  # 🪛 Рип Индра
    82: "5244664511666861478",  # 🪞 Король теста
    83: "5415625577509989123",  # 🔥 Рипер
    84: "5415878709997512354",  # ☁ Тиран небес
    85: "5415997830915466992",  # ⚛️ Чёрная борода
    86: "5415715290786869004",  # 🗡 Ло
    87: "5220186290456120696",  # 🔲 профиль Roblox
}

# Обычный символ, который виден, если премиум-эмодзи не отображается (колонка «если скопировать»).
EMOJI_FALLBACK: dict[int, str] = {
    1: "📍", 2: "▫️", 3: "▫️", 4: "▫️", 5: "▫️", 6: "▫️", 7: "▫️", 8: "⚠️", 9: "🎁",
    10: "📝", 11: "🕐", 12: "▫️", 13: "▫️", 14: "❌", 15: "⛔", 16: "🚫", 17: "✉️",
    18: "▫️", 19: "❗", 20: "✔️", 21: "⚙️", 22: "🔼", 23: "▶️", 24: "✏️", 25: "📌",
    26: "🔗", 27: "🗑", 28: "⭐", 29: "👑", 30: "✨", 31: "▫️", 32: "▫️", 33: "🩸",
    34: "➡️", 35: "▫️", 36: "▫️", 37: "⚠️", 38: "⏬", 39: "🔍", 40: "⚖️", 41: "▫️",
    42: "▫️", 43: "▫️", 44: "👤", 45: "🤝", 46: "❓", 47: "🔴", 48: "😔", 49: "🧭",
    50: "⚓", 51: "🏝", 52: "🌊", 53: "👼", 54: "🦈", 55: "🙍‍♂️", 56: "🤖", 57: "👻",
    58: "🐇", 59: "⚔️", 60: "💬", 61: "🧭", 62: "🟢", 63: "🔙", 64: "🗓", 65: "🔥",
    66: "🌋", 67: "💙", 68: "🪙", 69: "💾", 70: "💾", 71: "⚙️", 72: "🏆", 73: "🖥",
    74: "🛍", 75: "💎", 76: "🔴", 77: "👍", 78: "ℹ️", 79: "🔖", 80: "🐬", 81: "🪛", 82: "🪞", 83: "🔥",
    84: "☁", 85: "⚛️", 86: "🗡", 87: "🔲",
}

_PH = re.compile(r"\(\{([0-9._]+)\}\)")


def tg_emoji(number: int, fallback: str | None = None) -> str:
    emoji_id = PREMIUM_EMOJI.get(number)
    char = fallback or EMOJI_FALLBACK.get(number, "▫️")
    if not emoji_id:
        return char
    return f'<tg-emoji emoji-id="{emoji_id}">{char}</tg-emoji>'


def E(spec: str) -> str:
    """'1.3.12_2' -> эмодзи 1,3,12 слитно, пробел, эмодзи 2."""
    groups = []
    for group in spec.split("_"):
        items = [tg_emoji(int(x)) for x in group.split(".") if x.isdigit()]
        if items:
            groups.append("".join(items))
    return " ".join(groups)


def R(text: str) -> str:
    """Заменяет все ({...}) в готовом HTML-тексте на Premium Emoji."""
    return _PH.sub(lambda m: E(m.group(1)), text)


def esc(value: object) -> str:
    """Экранирует пользовательские данные и гасит ({N}) внутри них."""
    return html.escape(str(value if value is not None else ""), quote=False).replace("({", "(\u200b{")


def custom_emoji_html(emoji_id: str | None, fallback: str) -> str:
    if not emoji_id:
        return fallback
    return f'<tg-emoji emoji-id="{esc(emoji_id)}">{fallback}</tg-emoji>'


def clean_btn_text(text: str) -> str:
    return re.sub(r"\s+", " ", _PH.sub("", text)).strip()


BACK_ICON = "5875082500023258804"    # ↩️
CANCEL_ICON = "5778527486270770928"  # ✖️
ROBLOX_ICON = "5884343982816759327"  # ↗️


def btn(text: str, cb: str | None = None, url: str | None = None, icon_id: str | None = None,
        style: str | None = None) -> InlineKeyboardButton:
    """Кнопка. ({N}) в тексте превращается в icon_custom_emoji_id (Telegram не принимает <tg-emoji> в кнопках).
    «Назад» и «Отмена» автоматически красные (style=danger) с иконками ↩️ и ✖️."""
    label = clean_btn_text(text) or "•"
    low = label.strip().lower()
    if low.startswith("назад"):
        icon_id, style = BACK_ICON, "danger"
    elif low.startswith("отмен"):
        icon_id, style = CANCEL_ICON, "danger"
    kwargs: dict = {"text": label}
    if cb:
        kwargs["callback_data"] = cb
    if url:
        kwargs["url"] = url
    if not icon_id:
        m = _PH.search(text)
        if m:
            first = next((x for x in re.split(r"[._]", m.group(1)) if x.isdigit()), None)
            icon_id = PREMIUM_EMOJI.get(int(first)) if first else None
    if icon_id:
        kwargs["icon_custom_emoji_id"] = icon_id
    if style:
        kwargs["style"] = style
    return InlineKeyboardButton(**kwargs)


def kb(*rows: list) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


# ============================ КОНСТАНТЫ ============================
FRUITS = [
    ("rocket", "Rocket"), ("spin", "Spin"), ("blade", "Blade"), ("spring", "Spring"),
    ("bomb", "Bomb"), ("smoke", "Smoke"), ("spike", "Spike"), ("flame", "Flame"),
    ("ice", "Ice"), ("sand", "Sand"), ("dark", "Dark"), ("eagle", "Eagle"),
    ("diamond", "Diamond"), ("light", "Light"), ("rubber", "Rubber"), ("ghost", "Ghost"),
    ("magma", "Magma"), ("quake", "Quake"), ("buddha", "Buddha"), ("love", "Love"),
    ("creation", "Creation"), ("spider", "Spider"), ("sound", "Sound"), ("phoenix", "Phoenix"),
    ("portal", "Portal"), ("lightning", "Lightning"), ("pain", "Pain"), ("blizzard", "Blizzard"),
    ("gravity", "Gravity"), ("mammoth", "Mammoth"), ("trex", "T-Rex"), ("dough", "Dough"),
    ("shadow", "Shadow"), ("venom", "Venom"), ("gas", "Gas"), ("spirit", "Spirit"),
    ("tiger", "Leopard"), ("yeti", "Yeti"), ("kitsune", "Kitsune"), ("control", "Control"),
    ("dragon", "Dragon"), ("magnet", "Magnet"),
]


# ====================== ЭМОДЗИ ПО УМОЛЧАНИЮ (вшиты в код) ======================
# Скопированы из базы (Supabase, таблица config). Если эмодзи задано через /addemoji — оно главнее,
# если не задано — берётся отсюда. Менять эмодзи без базы можно прямо в этих словарях.
DEFAULT_FRUIT_EMOJI: dict[str, str] = {  # обычные (физические) фрукты, ключ = ключ из FRUITS
    "blade": "5444997248234595360",
    "blizzard": "5442722118158559913",
    "bomb": "5445070486016928963",
    "buddha": "5445214101133370396",
    "control": "5442631322549922142",
    "creation": "5445258957771813066",
    "dark": "5445093807689345495",
    "diamond": "5443064628915514448",
    "dough": "5445041366138661382",
    "dragon": "5445035537868040673",
    "eagle": "5442808528605588802",
    "flame": "5445193794527996791",
    "gas": "5445356968925506275",
    "ghost": "5443000930255549392",
    "gravity": "5444925221633041746",
    "ice": "5442792327988948982",
    "kitsune": "5443005663309509834",
    "light": "5442964667846670167",
    "lightning": "5445236370538801705",
    "love": "5444986403442176099",
    "magma": "5445182399979759437",
    "magnet": "5444995354154019085",
    "mammoth": "5442765248220148169",
    "pain": "5445165795636193836",
    "phoenix": "5445384164658423671",
    "portal": "5445287944506094457",
    "quake": "5444884758746148420",
    "rocket": "5442999714779803133",
    "rubber": "5445228184331134450",
    "sand": "5444988915998043374",
    "shadow": "5444901290075269124",
    "smoke": "5442679164190634959",
    "sound": "5444901139751415111",
    "spider": "5442695618210342840",
    "spike": "5442777493171909040",
    "spin": "5442966364358749217",
    "spirit": "5444967088974245095",
    "spring": "5442872399064248509",
    "tiger": "5442824475819156486",
    "trex": "5444915416222705970",
    "venom": "5444974128425644016",
    "yeti": "5442840453097498008",
    # Dragon физический — два разных фрукта, у каждого своё эмодзи (настройка: /addemoji → Dragon West/East)
    "dragon_west": "5442695764239233459",
    "dragon_east": "5445035537868040673",
}
DEFAULT_PERM_EMOJI: dict[str, str] = {  # Permanent-фрукты; Dragon тут один (включает West и East)
    "blade": "5445067578324068975",
    "blizzard": "5442843790287089984",
    "bomb": "5443098039466112577",
    "buddha": "5442773288398925379",
    "control": "5445223305248285299",
    "creation": "5445159812746751002",
    "dark": "5442760008360044291",
    "diamond": "5442928607301251972",
    "dough": "5443074241052324400",
    "dragon": "5393549467083382017",
    "eagle": "5445061492355409139",
    "flame": "5445414212249625817",
    "gas": "5445355147859372411",
    "ghost": "5442600278526308577",
    "gravity": "5444983113497224026",
    "ice": "5442962889730206590",
    "kitsune": "5443052048956302934",
    "light": "5445326324333849091",
    "lightning": "5445116287548172424",
    "love": "5445110721270555872",
    "magma": "5442963151723216979",
    "magnet": "5445247653417888217",
    "mammoth": "5445331710222839958",
    "pain": "5442846019375117494",
    "phoenix": "5445097509951156447",
    "portal": "5445294498626184191",
    "quake": "5442873833583324495",
    "rocket": "5445244157314506580",
    "rubber": "5445167152845857389",
    "sand": "5445406528553135247",
    "shadow": "5445140236285814539",
    "smoke": "5444896002970527328",
    "sound": "5442981529888268897",
    "spider": "5442954024917707886",
    "spike": "5444880575447999328",
    "spin": "5443031647861649336",
    "spirit": "5444911383248415213",
    "spring": "5445250526751010665",
    "tiger": "5444910305211624733",
    "trex": "5445232006852029998",
    "venom": "5445057613999941281",
    "yeti": "5442840453097498008",
}
DEFAULT_RACE_EMOJI: dict[str, str] = {
    "angel": "5274053607073819857",
    "cyborg": "5271808786581991719",
    "ghoul": "5273844996217285360",
    "human": "5273728031372914774",
    "mink": "5274109639217163111",
    "shark": "5274246975091417030",
}
DEFAULT_TRADE_EMOJI: dict[str, str] = {  # предметы каталога трейдов (gamepass / прочее) по id
    "g1": "5393605679615351026",
    "g2": "5393237265910636399",
    "g3": "5391220679980919221",
    "g4": "5393534743935491159",
    "g5": "5393146904093694324",
    "g6": "5393213184029002494",
    "g102": "5393511048600921061",
    "g103": "5393277535524003009",
    "g104": "5391123119798787728",
    "o105": "5444921631040384286",
    "o106": "5442607893503328500",
    "o107": "5445327960716390273",
    "o108": "5445280952299334902",
    "o109": "5775937998948404844",
    "x110": "5445009123819170179",
    "x111": "5443026193253185140",
}

# Физический Dragon — два фрукта. В стоке он по-прежнему один («dragon»), в Permanent — один («dragon»).
DRAGON_PHYS = [("dragon_west", "Dragon West"), ("dragon_east", "Dragon East")]
DRAGON_PHYS_IDS = {k for k, _ in DRAGON_PHYS}
# Для настройки эмодзи: все фрукты стока + два физических Dragon в конце
EMOJI_FRUITS = FRUITS + DRAGON_PHYS
# Обычные (физические) фрукты в трейдах: вместо одного Dragon — West и East
TRADE_PHYS_FRUITS = ([x for k, n in FRUITS for x in (DRAGON_PHYS if k == "dragon" else [(k, n)])]
                     + [("x111", "Meme-Meme")])  # Meme-Meme — только физический, в Permanent его нет
TRADE_SKINS = [  # (id = имя файла картинки на GitHub без .png, название)
    ("ArcsteelMagnet", "Arcsteel Magnet"),
    ("AzuraBomb", "Azura Bomb"),
    ("CelebrationBomb", "Celebration Bomb"),
    ("DiamondEmerald", "Diamond Emerald"),
    ("DiamondRoseQuartz", "Diamond Rose Quartz"),
    ("DiamondRuby", "Diamond Ruby"),
    ("DiamondTopaz", "Diamond Topaz"),
    ("EagleGlacier", "Eagle Glacier"),
    ("EagleMatrix", "Eagle Matrix"),
    ("EagleParro", "Eagle Parro"),
    ("EagleRequiem", "Eagle Requiem"),
    ("EmberDracon", "Ember Dracon"),
    ("GasHellfire", "Gas Hellfire"),
    ("KitsuneEmpyrean", "Kitsune Empyrean"),
    ("KitsuneEmpyreanGalaxy", "Kitsune Empyrean Galaxy"),
    ("LightningGreen", "Lightning Green"),
    ("LightningPurple", "Lightning Purple"),
    ("LightningRed", "Lightning Red"),
    ("LightningYellow", "Lightning Yellow"),
    ("LimeBlade", "Lime Blade"),
    ("NuclearBomb", "Nuclear Bomb"),
    ("PainCelestial", "Pain Celestial"),
    ("PainFrustration", "Pain Frustration"),
    ("PainSadness", "Pain Sadness"),
    ("PainSuperSpirit", "Pain Super Spirit"),
    ("PainTorment", "Pain Torment"),
    ("PortalDivine", "Portal Divine"),
    ("RunicFiend", "Runic Fiend"),
    ("ScarletGhost", "Scarlet Ghost"),
    ("StarlightGravity", "Starlight Gravity"),
    ("TermiteBomb", "Termite Bomb"),
    ("TigerWerewolf", "Tiger Werewolf"),
    ("YetiFiend", "Yeti Fiend"),
    ("Moonstone", "Moonstone"),
    ("BluesteelRocket", "Bluesteel Rocket"),
    ("SundownDark", "Sundown Dark"),
    ("SnowTiger", "Snow Tiger"),
    ("NorthDragon", "North Dragon"),
    ("RavenousVenom", "Ravenous Venom"),
    ("DaydreamPortal", "Daydream Portal"),
]
TRADE_HIDDEN_CATALOG = {"dragon", "dragon west", "dragon east", "meme-meme"}  # вшиты в код, из каталога скрываем

# Фрукты для рейдов: ключ -> (название, {навык: цена}). Порядок навыков = порядок кнопок.
RAID_FRUITS: dict[str, tuple[str, dict[str, int]]] = {
    "flame": ("Пламя", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "ice": ("Лёд", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "sand": ("Песок", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "dark": ("Тьма", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "light": ("Свет", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "magma": ("Магма", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "quake": ("Дрожь", {"Z": 1000, "X": 3000, "C": 5000, "V": 8000}),
    "buddha": ("Будда", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "spider": ("Паук", {"Z": 800, "X": 3500, "C": 4500, "V": 6000, "F": 2500}),
    "phoenix": ("Феникс", {"Z": 500, "X": 3000, "C": 4000, "V": 5000, "F": 2000}),
    "dough": ("Тесто", {"Z": 500, "X": 3000, "C": 4000, "M1": 4000, "V": 5000, "F": 2000}),
}
CHIP_FRUITS = {"phoenix", "dough"}

RACES = [("human", "Хуман"), ("cyborg", "Киборг"), ("angel", "Ангел"),
         ("shark", "Шарк"), ("ghoul", "Гуль"), ("mink", "Минк")]

# Морские ивенты: ключ -> (название, номер эмодзи)
SEA_EVENTS = {
    "leviathan": ("Левиафан", 67),
    "volcano": ("Вулканический остров", 66),
    "kitsune": ("Остров Китсуне", 65),
    "seabeast": ("Морской зверь", 52),
    "mirage": ("Остров Мираж", 51),
    "terror": ("Терроршарк", 50),
    "ship": ("Рейд на корабль", 68),
    "other": ("Другое", 0),
}
# Ивенты (отдельная тема): ключ -> (название, номер эмодзи)
EVENTS = {
    "rip": ("Рип Индра", 81),
    "doughking": ("Король теста", 82),
    "reaper": ("Рипер", 83),
    "tyrant": ("Тиран небес", 84),
    "blackbeard": ("Чёрная борода", 85),
    "law": ("Ло", 86),
}
KIND_EMOJI = {"raid": 69, "trade": 48, "trial": 71, "sea": 49, "event": 72}
KIND_TITLE = {"raid": "Рейд", "trade": "Трейд", "trial": "Триал", "sea": "Морской ивент", "event": "Ивент"}

PERM_RIGHTS = [  # (ключ, название, номер эмодзи, поле Telegram)
    ("info", "Изменение профиля группы", 24, "can_change_info"),
    ("delete", "Удаление сообщений", 27, "can_delete_messages"),
    ("restrict", "Блокировка пользователей", 16, "can_restrict_members"),
    ("invite", "Пригласительные ссылки", 26, "can_invite_users"),
    ("pin", "Закрепление сообщений", 25, "can_pin_messages"),
    ("tags", "Изменение тегов участников", 24, "can_manage_tags"),
    ("video", "Управление трансляциями", 23, "can_manage_video_chats"),
    ("promote", "Назначение администраторов", 22, "can_promote_members"),
    ("topics", "Управление темами", 21, "can_manage_topics"),
]

# ============================ ГЛОБАЛЬНОЕ ============================
db: asyncpg.Pool | None = None
bot: Bot | None = None
BOT_USERNAME = "duosup_bot"

dp = Dispatcher(storage=MemoryStorage())
_locks: dict[tuple, asyncio.Lock] = {}


def lock_for(*key) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())


def pool() -> asyncpg.Pool:
    if db is None:
        raise RuntimeError("База данных не инициализирована")
    return db


def B() -> Bot:
    if bot is None:
        raise RuntimeError("Бот не инициализирован")
    return bot


def now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def fmt_dt(ts: int | None = None) -> str:
    dt = datetime.fromtimestamp(ts or now_ts(), MSK)
    return dt.strftime("%H:%M:%S МСК")


def fmt_date(ts: int | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, MSK).strftime("%d.%m.%Y")


def num(n: int) -> str:
    """Номер наказания: #-00032."""
    return f"#-{n:05d}"


def app_num(n: int) -> str:
    """Номер заявки: #00045."""
    return f"#{n:05d}"


def thousands(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def thread(topic: int | None) -> int | None:
    return topic if topic and topic > 1 else None


def chat_link_id(chat_id: int) -> str:
    s = str(chat_id)
    return s[4:] if s.startswith("-100") else s.lstrip("-")


def msg_url(chat_id: int, message_id: int | None) -> str | None:
    if not message_id or not str(chat_id).startswith("-100"):
        return None
    return f"https://t.me/c/{chat_link_id(chat_id)}/{message_id}"


def link(label: str, url: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{esc(label)}</a>'


def mention(user_id: int, username: str | None = None, name: str | None = None) -> str:
    if username:
        return "@" + esc(username)
    return f'<a href="tg://user?id={user_id}">{esc(name or user_id)}</a>'


CONTACT = "({19})Если нашли ошибки в команде свяжитесь с нами.\n" + f'<u>{link("Contact Us", LINKS["contact"])}</u>'


async def get_config(key: str) -> str | None:
    return await pool().fetchval("SELECT value FROM config WHERE key=$1", key)


async def set_config(key: str, value: object) -> None:
    await pool().execute(
        "INSERT INTO config (key, value) VALUES ($1, $2) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
        key, str(value),
    )


async def next_number(conn, counter: str) -> int:
    return int(await conn.fetchval(
        """INSERT INTO config (key, value) VALUES ($1, '1')
           ON CONFLICT (key) DO UPDATE SET value=(config.value::BIGINT + 1)::TEXT
           RETURNING value::BIGINT""",
        counter,
    ))


async def main_chat() -> int | None:
    v = await get_config("hublox_id")
    return int(v) if v else None


async def admin_chat() -> int | None:
    v = await get_config("hubsup_id")
    return int(v) if v else None


# ============================== БАЗА ==============================
async def init_db() -> None:
    global db
    db = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10, command_timeout=30)
    statements = [
        "CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS users (
            user_id BIGINT PRIMARY KEY, warns INT NOT NULL DEFAULT 0 CHECK (warns >= 0),
            banned BOOL NOT NULL DEFAULT FALSE, ban_until BIGINT)""",
        """CREATE TABLE IF NOT EXISTS warn_logs (
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, warn_number TEXT NOT NULL UNIQUE,
            reason TEXT NOT NULL, moderator_id BIGINT NOT NULL, chat_id BIGINT NOT NULL,
            message_id BIGINT, created_at BIGINT NOT NULL, is_active BOOL NOT NULL DEFAULT TRUE)""",
        """CREATE TABLE IF NOT EXISTS ban_logs (
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, ban_number TEXT NOT NULL UNIQUE,
            reason TEXT NOT NULL, moderator_id BIGINT NOT NULL, chat_id BIGINT NOT NULL,
            message_id BIGINT, created_at BIGINT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS unban_logs (
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, unban_number TEXT NOT NULL UNIQUE,
            moderator_id BIGINT NOT NULL, chat_id BIGINT NOT NULL, message_id BIGINT, created_at BIGINT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS unwarn_logs (
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, unwarn_number TEXT NOT NULL UNIQUE,
            moderator_id BIGINT NOT NULL, chat_id BIGINT NOT NULL, message_id BIGINT, created_at BIGINT NOT NULL)""",
        "CREATE TABLE IF NOT EXISTS rules (version TEXT PRIMARY KEY, rule_text TEXT NOT NULL, created_at BIGINT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS appeals (
            id BIGSERIAL PRIMARY KEY, appeal_number TEXT NOT NULL UNIQUE, user_id BIGINT NOT NULL,
            username TEXT, violation_number TEXT NOT NULL, violation_type TEXT NOT NULL DEFAULT 'warn',
            appeal_text TEXT NOT NULL, created_at BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'pending')""",
        "ALTER TABLE appeals ADD COLUMN IF NOT EXISTS violation_type TEXT NOT NULL DEFAULT 'warn'",
        "CREATE TABLE IF NOT EXISTS appeal_blocks (user_id BIGINT PRIMARY KEY, block_until BIGINT NOT NULL)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS messages_count BIGINT NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS joined_at BIGINT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS verified BOOL NOT NULL DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_tag TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_comment TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_comment_blocks TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS roblox_username TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS roblox_prompt_pending BOOL NOT NULL DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS achievements TEXT",
        "ALTER TABLE rules ADD COLUMN IF NOT EXISTS is_html BOOL NOT NULL DEFAULT FALSE",
        """CREATE TABLE IF NOT EXISTS wiki_entries (
            id SERIAL PRIMARY KEY,
            title TEXT NOT NULL,
            norm TEXT NOT NULL UNIQUE,
            category TEXT NOT NULL DEFAULT 'Другое',
            aliases TEXT NOT NULL DEFAULT '[]',
            obtain TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            photos TEXT NOT NULL DEFAULT '[]',
            updated_at BIGINT NOT NULL DEFAULT 0)""",
        "ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS videos TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS skills TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS stats TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS notes TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE warn_logs ADD COLUMN IF NOT EXISTS expires_at BIGINT",
        "ALTER TABLE warn_logs ADD COLUMN IF NOT EXISTS remaining BIGINT",
        "ALTER TABLE warn_logs ADD COLUMN IF NOT EXISTS removed_at BIGINT",
        "ALTER TABLE warn_logs ADD COLUMN IF NOT EXISTS removed_reason TEXT",
        "ALTER TABLE rules ADD COLUMN IF NOT EXISTS blocks TEXT",
        """CREATE TABLE IF NOT EXISTS admin_test_q (
            id SERIAL PRIMARY KEY, pos INT NOT NULL DEFAULT 0, kind TEXT NOT NULL, question TEXT NOT NULL,
            options TEXT NOT NULL DEFAULT '[]', correct INT)""",
        """CREATE TABLE IF NOT EXISTS admin_search (
            id SERIAL PRIMARY KEY, opened_at BIGINT NOT NULL, closed_at BIGINT, questions TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS admin_attempt (
            id SERIAL PRIMARY KEY, search_id INT NOT NULL, user_id BIGINT NOT NULL, started_at BIGINT NOT NULL,
            finished_at BIGINT, status TEXT NOT NULL DEFAULT 'in_progress', correct INT, total INT,
            answers TEXT NOT NULL DEFAULT '[]', admin_chat BIGINT, admin_msg BIGINT,
            decision TEXT, decided_by BIGINT, decided_at BIGINT, UNIQUE (search_id, user_id))""",
        """CREATE TABLE IF NOT EXISTS applications (
            id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, kind TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active', chat_message_id BIGINT,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb, created_at BIGINT NOT NULL,
            claimed_by BIGINT, claimed_at BIGINT)""",
        "CREATE INDEX IF NOT EXISTS applications_active_idx ON applications(kind, status)",
        "CREATE TABLE IF NOT EXISTS captcha_pending (user_id BIGINT PRIMARY KEY, chat_id BIGINT NOT NULL, joined_at BIGINT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS link_whitelist (id BIGSERIAL PRIMARY KEY, value TEXT NOT NULL UNIQUE, created_at BIGINT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS questions (
            id BIGSERIAL PRIMARY KEY, question_number TEXT NOT NULL UNIQUE, user_id BIGINT NOT NULL,
            username TEXT, question_text TEXT NOT NULL, created_at BIGINT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', answered_by BIGINT, answer_text TEXT)""",
        "ALTER TABLE questions ADD COLUMN IF NOT EXISTS claimed_by BIGINT",
        "ALTER TABLE questions ADD COLUMN IF NOT EXISTS claimed_at BIGINT",
        "ALTER TABLE questions ADD COLUMN IF NOT EXISTS dm_msg BIGINT",
        "ALTER TABLE questions ADD COLUMN IF NOT EXISTS card_chat BIGINT",
        "ALTER TABLE questions ADD COLUMN IF NOT EXISTS card_msg BIGINT",
        """CREATE TABLE IF NOT EXISTS moderators (
            user_id BIGINT PRIMARY KEY, username TEXT,
            level INT NOT NULL DEFAULT 0 CHECK (level BETWEEN 0 AND 7), role TEXT,
            lives INT NOT NULL DEFAULT 3 CHECK (lives >= 0),
            simulator_data INT NOT NULL DEFAULT 0 CHECK (simulator_data >= 0), activity_month TEXT)""",
        "ALTER TABLE moderators ADD COLUMN IF NOT EXISTS lives INT NOT NULL DEFAULT 3",
        "ALTER TABLE moderators ADD COLUMN IF NOT EXISTS simulator_data INT NOT NULL DEFAULT 0",
        "ALTER TABLE moderators ADD COLUMN IF NOT EXISTS activity_month TEXT",
        """CREATE TABLE IF NOT EXISTS admin_punishment_requests (
            id BIGSERIAL PRIMARY KEY, requester_id BIGINT NOT NULL, target_id BIGINT NOT NULL,
            action TEXT NOT NULL, reason TEXT NOT NULL, chat_id BIGINT NOT NULL,
            source_message_id BIGINT, status TEXT NOT NULL DEFAULT 'pending',
            created_at BIGINT NOT NULL, decided_by BIGINT)""",
        "CREATE TABLE IF NOT EXISTS templates (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS known_users (
            user_id BIGINT PRIMARY KEY, username TEXT, full_name TEXT, updated_at BIGINT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS known_users_username_lower_idx ON known_users (LOWER(username))",
        """CREATE TABLE IF NOT EXISTS reports (
            id BIGSERIAL PRIMARY KEY, report_number TEXT NOT NULL UNIQUE, reporter_id BIGINT NOT NULL,
            violator_id BIGINT NOT NULL, chat_id BIGINT NOT NULL, message_id BIGINT NOT NULL,
            reason TEXT NOT NULL, created_at BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            reviewed_by BIGINT, UNIQUE (chat_id, message_id))""",
        """CREATE TABLE IF NOT EXISTS unique_roles (
            user_id BIGINT PRIMARY KEY, username TEXT, role TEXT NOT NULL, created_at BIGINT NOT NULL)""",
        "CREATE TABLE IF NOT EXISTS stock_subs (user_id BIGINT NOT NULL, fruit TEXT NOT NULL, PRIMARY KEY (user_id, fruit))",
        "CREATE TABLE IF NOT EXISTS stock_history (kind TEXT NOT NULL, fruit TEXT NOT NULL, seen_at BIGINT NOT NULL, PRIMARY KEY (kind, fruit, seen_at))",
        # новое: права, выданные через /premmod
        """CREATE TABLE IF NOT EXISTS admin_rights (
            user_id BIGINT PRIMARY KEY, role TEXT, rights JSONB NOT NULL DEFAULT '{}'::jsonb,
            updated_at BIGINT NOT NULL)""",
    ]
    async with pool().acquire() as conn:
        for st in statements:
            await conn.execute(st)
        for counter in ("warn_counter", "ban_counter", "unban_counter", "unwarn_counter",
                        "appeal_counter", "report_counter", "question_counter"):
            await conn.execute("INSERT INTO config (key, value) VALUES ($1, '0') ON CONFLICT (key) DO NOTHING", counter)
        for key in ("link_code", "hublox_id", "hubsup_id"):
            await conn.execute("INSERT INTO config (key, value) VALUES ($1, '') ON CONFLICT (key) DO NOTHING", key)
        await conn.execute(
            """INSERT INTO moderators (user_id, username, level, role) VALUES ($1, $2, 7, 'Создатель')
               ON CONFLICT (user_id) DO UPDATE SET username=EXCLUDED.username, level=7, role='Создатель'""",
            CREATOR_ID, CREATOR_USERNAME or None,
        )


# ======================= ПОЛЬЗОВАТЕЛИ И РАНГИ =======================
_REMEMBER_CACHE: dict[int, tuple] = {}  # user_id -> ((username, full_name), время последней записи)


async def remember_user(user, *, count_message: bool = False, joined: bool = False) -> None:
    if not user or user.is_bot:
        return
    key = (user.username, user.full_name)
    last = _REMEMBER_CACHE.get(user.id)
    # Нажатия кнопок и обычные сообщения вне группы не меняют счётчики — пишем в базу,
    # только если изменилось имя/ник или прошло больше 10 минут. Раньше на каждое нажатие шло 3 записи в базу.
    if last and last[0] == key and not count_message and not joined and now_ts() - last[1] < 600:
        return
    _REMEMBER_CACHE[user.id] = (key, now_ts())
    p = pool()
    await p.execute(
        """INSERT INTO known_users (user_id, username, full_name, updated_at) VALUES ($1,$2,$3,$4)
           ON CONFLICT (user_id) DO UPDATE SET username=EXCLUDED.username, full_name=EXCLUDED.full_name,
           updated_at=EXCLUDED.updated_at""",
        user.id, user.username, user.full_name, now_ts(),
    )
    await p.execute(
        """INSERT INTO users (user_id, joined_at, messages_count) VALUES ($1, $2, $3)
           ON CONFLICT (user_id) DO UPDATE SET
             messages_count = users.messages_count + $3,
             joined_at = COALESCE(users.joined_at, $2)""",
        user.id, now_ts(), 1 if count_message else 0,
    )
    if user.username:
        await p.execute("UPDATE moderators SET username=$2 WHERE user_id=$1", user.id, user.username)


NY_TITLE_KEY = "ny2027"
NY_TITLE_NAME = "Новый 2027 год"
NY_GIFT = ("sword", "baddy_sword")  # подарок тому, кто получил титул (один раз)
GD.TITLE_NAMES.setdefault(NY_TITLE_KEY, NY_TITLE_NAME)  # титул можно выбрать в профиле, как и остальные
_NY_UNTIL: int | None = None  # кэш окна: читаем из конфига один раз и обновляем при /new2027year


async def ny_until() -> int:
    global _NY_UNTIL
    if _NY_UNTIL is None:
        raw = await get_config("ny2027_until")
        _NY_UNTIL = int(raw) if raw else 0
    return _NY_UNTIL


async def ny_grant_on_message(msg: Message) -> None:
    """Пока окно открыто, каждый, кто пишет в основной чат, получает титул «Новый 2027 год»."""
    if msg.from_user.is_bot:
        return
    if await ny_until() <= now_ts():
        return
    chat = await main_chat()
    if chat and msg.chat.id == chat:
        if await game_give(msg.from_user.id, "title", NY_TITLE_KEY):  # True только при первом получении титула
            await game_give(msg.from_user.id, *NY_GIFT)


class RememberMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        try:
            if isinstance(event, Message) and event.text and event.text.startswith("/") and event.from_user:
                LOG.info("команда: %s от=%s чат=%s(%s) тема=%s", event.text.split()[0][:40], event.from_user.id,
                         event.chat.id, event.chat.type, getattr(event, "message_thread_id", None))
        except Exception:
            pass
        try:
            user = getattr(event, "from_user", None)
            if user:
                in_group = isinstance(event, Message) and event.chat.type in ("group", "supergroup")
                await remember_user(user, count_message=in_group)
        except Exception:
            LOG.exception("remember_user failed")
        try:
            if isinstance(event, Message) and event.from_user:
                await ny_grant_on_message(event)
        except Exception:
            LOG.exception("ny title grant failed")
        return await handler(event, data)


def rank_from_level(level: int) -> int:
    """Старые уровни 0–7 -> ранги 0–3 (0 участник, 1 админ, 2 глав. админ, 3 создатель)."""
    if level >= 7:
        return 3
    if level in (2, 6):
        return 2
    if level > 0:
        return 1
    return 0


async def rank_of(user_id: int) -> int:
    if user_id == CREATOR_ID:
        return 3
    level = await pool().fetchval("SELECT level FROM moderators WHERE user_id=$1", user_id)
    return rank_from_level(int(level or 0))


RANK_NAMES = {0: "Участник", 1: "Админ", 2: "Главный админ", 3: "Создатель"}


async def get_rights(user_id: int) -> dict:
    row = await pool().fetchrow("SELECT rights FROM admin_rights WHERE user_id=$1", user_id)
    if not row:
        return {}
    import json
    value = row["rights"]
    return json.loads(value) if isinstance(value, str) else dict(value or {})


async def max_warns_for(user_id: int) -> int:
    """4 — создателю, главным админам и админам с правом блокировки; 3 — остальным админам."""
    rank = await rank_of(user_id)
    if rank >= 2:
        return 4
    if rank == 1 and (await get_rights(user_id)).get("restrict"):
        return 4
    return 3


CMD_PERMS = [  # (ключ, название, ранг, которому команда доступна по умолчанию)
    ("warn", "/warn — выдать варн", 1),
    ("ban", "/ban — выдать бан", 1),
    ("unwarn", "/unwarn — снять варн", 2),
    ("unban", "/unban — снять бан", 2),
    ("del", "/del — удалить сообщение", 2),
    ("award", "Наградить — выдать награду", 1),
    ("appeals", "Апелляции — рассматривать", 2),
    ("reports", "Репорты — рассматривать", 1),
    ("questions", "Вопросы — отвечать", 2),
]
PERMS_DEFAULT_OFF = {"appeals", "reports", "questions"}  # эти права по умолчанию выключены у всех, кроме создателя
PERMS_ALL_OFF = os.getenv("PERMS_ALL_OFF", "").strip().lower() in ("1", "true", "yes")  # =1 — выключить по умолчанию вообще всё


async def perm_default(user_id: int, cmd: str, min_rank: int) -> bool:
    if PERMS_ALL_OFF or cmd in PERMS_DEFAULT_OFF:
        return False
    return await rank_of(user_id) >= min_rank


async def cmd_overrides(user_id: int) -> dict:
    raw = await get_config(f"cmdperm_{user_id}")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


async def can_use(user_id: int, cmd: str, min_rank: int) -> bool:
    """Можно ли пользователю команду: личная настройка из /adminpanel, иначе — по рангу."""
    if user_id == CREATOR_ID:
        return True
    override = await cmd_overrides(user_id)
    if cmd in override:
        return bool(override[cmd])
    return await perm_default(user_id, cmd, min_rank)


async def user_row(user_id: int):
    return await pool().fetchrow("SELECT * FROM users WHERE user_id=$1", user_id)


async def is_banned(user_id: int) -> bool:
    return bool(await pool().fetchval("SELECT banned FROM users WHERE user_id=$1", user_id))


async def get_warns(user_id: int) -> int:
    return int(await pool().fetchval("SELECT warns FROM users WHERE user_id=$1", user_id) or 0)


_SERVICE_FIELDS = ("forum_topic_created", "forum_topic_edited", "forum_topic_closed", "forum_topic_reopened",
                   "general_forum_topic_hidden", "general_forum_topic_unhidden", "new_chat_members",
                   "left_chat_member", "pinned_message", "new_chat_title")


def real_reply(msg: Message):
    """Сообщение, на которое ОСОЗНАННО ответили. В группах с темами у каждого сообщения reply_to_message —
    это стартовое (служебное) сообщение темы, его автор — создатель темы. Его за ответ не считаем,
    иначе /profile у участников показывал профиль создателя темы."""
    r = msg.reply_to_message
    if r is None:
        return None
    if any(getattr(r, f, None) for f in _SERVICE_FIELDS):
        return None
    thread = getattr(msg, "message_thread_id", None)
    if thread and r.message_id == thread:
        return None
    return r


async def resolve_target(msg: Message, token: str | None):
    """Возвращает (id, username, full_name) или None. Приоритет: ответ на сообщение, затем @username."""
    reply = real_reply(msg)
    if reply and reply.from_user:
        u = reply.from_user
        if u.is_bot:
            return "bot"
        await remember_user(u)
        return u.id, u.username, u.full_name
    if token and token.startswith("@"):
        name = token[1:]
        if not re.fullmatch(r"[A-Za-z0-9_]{4,32}", name):
            return None
        row = await pool().fetchrow(
            "SELECT user_id, username, full_name FROM known_users WHERE LOWER(username)=LOWER($1)", name)
        if row:
            return row["user_id"], row["username"], row["full_name"]
        try:
            chat = await B().get_chat("@" + name)
            if chat.type == "private":
                return chat.id, chat.username, chat.full_name
        except Exception:
            pass
    return None


async def default_permissions(chat_id: int) -> ChatPermissions:
    try:
        chat = await B().get_chat(chat_id)
        if chat.permissions:
            return chat.permissions
    except Exception:
        pass
    return ChatPermissions(
        can_send_messages=True, can_send_audios=True, can_send_documents=True, can_send_photos=True,
        can_send_videos=True, can_send_video_notes=True, can_send_voice_notes=True, can_send_polls=True,
        can_send_other_messages=True, can_add_web_page_previews=True, can_invite_users=True,
    )


async def target_chats() -> list[int]:
    return [c for c in (await main_chat(), await admin_chat()) if c]


async def mute_everywhere(user_id: int, until: datetime | None) -> str | None:
    """Мут в основном и админ-чате. Возвращает текст ошибки, если не получилось нигде."""
    error = None
    ok = False
    for chat_id in await target_chats():
        try:
            await B().restrict_chat_member(chat_id, user_id, permissions=ChatPermissions(can_send_messages=False),
                                           until_date=until)
            ok = True
        except Exception as exc:  # бот не админ, пользователь админ, не участник и т.п.
            error = str(exc)
    return None if ok else error


async def unmute_everywhere(user_id: int) -> None:
    for chat_id in await target_chats():
        try:
            await B().restrict_chat_member(chat_id, user_id, permissions=await default_permissions(chat_id))
        except Exception:
            pass


async def strip_admin(user_id: int) -> None:
    for chat_id in await target_chats():
        try:
            await B().promote_chat_member(chat_id, user_id, can_manage_chat=False)
        except Exception:
            pass


def thread_kwargs(message: Message) -> dict:
    t = getattr(message, "message_thread_id", None) if getattr(message, "is_topic_message", False) else None
    return {"message_thread_id": t} if t else {}


async def say(target, text: str, markup=None, **kwargs):
    """Отправка с рендером Premium Emoji. target: Message | CallbackQuery."""
    message = target.message if isinstance(target, CallbackQuery) else target
    return await message.answer(R(text), reply_markup=markup, **kwargs)


ERROR_TTL = max(5, env_int("ERROR_TTL_SECONDS", 15))  # через сколько секунд исчезают ошибки в основном чате
_bg_tasks: set = set()
_spam_seen: dict[int, int] = {}


def spawn(coro) -> None:
    """Фоновая задача (ссылка хранится, чтобы её не убрал сборщик мусора)."""
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


async def _delete_quiet(message) -> None:
    try:
        await message.delete()
    except Exception:
        pass


async def _cleanup_later(delay: int, *messages) -> None:
    await asyncio.sleep(delay)
    for m in messages:
        if m is not None:
            await _delete_quiet(m)


def _is_error_text(text: str) -> bool:
    """Ответы, которые начинаются с ⚠️ / ❌ / ⛔ (эмодзи 8, 14, 15), считаются ошибками."""
    return text.lstrip().startswith(("({8})", "({14})", "({15})", tg_emoji(8), tg_emoji(14), tg_emoji(15)))


async def _in_main_chat(msg: Message) -> bool:
    try:
        return msg.chat.type in ("group", "supergroup") and msg.chat.id == await main_chat()
    except Exception:
        return False


async def reply(msg: Message, text: str, markup=None, **kwargs):
    sent = await msg.reply(R(text), reply_markup=markup, **kwargs)
    # В основном чате HuBBlox остаются только выполненные команды: ошибка и неудачная команда исчезают.
    # В админ-чате и в личке ничего не удаляется.
    if _is_error_text(text) and await _in_main_chat(msg):
        own = (msg.text or msg.caption or "").lstrip()
        failed_cmd = msg if (own.startswith("/") or own.lower().startswith("наградить")) else None
        spawn(_cleanup_later(ERROR_TTL, sent, failed_cmd))
    return sent


async def spam_notice(msg: Message, text: str) -> None:
    """Команда не там, где нужно. В основном чате: одно сообщение на 15 секунд, повторы тихо удаляются."""
    if not await _in_main_chat(msg):
        await reply(msg, text)
        return
    uid = msg.from_user.id if msg.from_user else 0
    now = now_ts()
    if len(_spam_seen) > 2000:
        for key in [k for k, v in _spam_seen.items() if now - v > 60]:
            _spam_seen.pop(key, None)
    if now - _spam_seen.get(uid, 0) < ERROR_TTL:
        await _delete_quiet(msg)  # спам: нового уведомления нет, сама команда удаляется
        return
    _spam_seen[uid] = now
    sent = await msg.reply(R(text))
    spawn(_cleanup_later(ERROR_TTL, sent, msg))


async def edit(cb: CallbackQuery, text: str, markup=None):
    try:  # сначала гасим индикатор загрузки на кнопке, потом редактируем — иначе кнопка «висит»
        await cb.answer()
    except Exception:
        pass
    try:
        await cb.message.edit_text(R(text), reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            LOG.warning("edit failed: %s", exc)


async def dm(user_id: int, text: str, markup=None) -> bool:
    try:
        await B().send_message(user_id, R(text), reply_markup=markup)
        return True
    except Exception:
        return False


async def to_admin_chat(topic_key: str, text: str, markup=None):
    """Сообщение в админ-чат (нужную тему). Если чат не привязан — в личку создателю."""
    chat_id = await admin_chat()
    if chat_id:
        try:
            return await B().send_message(chat_id, R(text), reply_markup=markup,
                                          message_thread_id=thread(TOPICS.get(topic_key)))
        except Exception:
            LOG.exception("send to admin chat failed")
    try:
        return await B().send_message(CREATOR_ID, R(text), reply_markup=markup)
    except Exception:
        return None


def topic_of(msg: Message) -> int | None:
    """Номер темы, в которой написано сообщение (None — общая тема / обычная группа)."""
    return msg.message_thread_id if getattr(msg, "is_topic_message", False) else None


async def admin_log(text: str, markup=None, topic: str = "modlog") -> None:
    """Лог модерации в админ-чат (по умолчанию — тема «Состав админ», для варнов/банов — свои темы). Без запасного варианта в ЛС."""
    chat_id = await admin_chat()
    if not chat_id:
        return
    try:
        await B().send_message(chat_id, R(text), reply_markup=markup,
                               message_thread_id=thread(TOPICS[topic]))
    except Exception:
        LOG.exception("admin_log failed")


# ============================ МОДЕРАЦИЯ ============================
e = tg_emoji

STAGES = (
    "• 1/4 — предупреждение {w}\n• 2/4 — мут на 5 минут {w}\n"
    "• 3/4 — мут на 24 часа {w}\n• 4/4 — бан {w}"
)


def stages_block() -> str:
    return STAGES.format(w=e(8))


def err_block(title: str, reasons: str, examples: str) -> str:
    return (
        f"{e(8)}<b>{title}</b>\n<blockquote>Возможные причины\n{reasons}\n"
        f"Пример применения команды:\n{examples}</blockquote>\n" + CONTACT
    )


ERR_WARN = err_block(
    "Ошибка выдачи варна",
    "• Не указано имя пользователя.\n    <i>Ответьте на сообщение нарушителя\n    либо укажите @username.</i>\n"
    "• Нет причины:\n    <i>({8})Укажите причину выдачи варна.</i>\n"
    "• Не указано кол-во варнов.\n    <i>({8})Укажите количество варнов.</i>",
    "• С ответом на сообщение:\n    <i>/warn (n) &lt;причина&gt;</i>\n• Без ответа:\n    <i>/warn (n) @username &lt;причина&gt;</i>",
)
ERR_BAN = err_block(
    "Ошибка выдачи бана",
    "• Не указано имя пользователя.\n    <i>Ответьте на сообщение нарушителя\n    либо укажите @username.</i>\n"
    "• Нет причины:\n    <i>({8})Укажите причину выдачи бана.</i>",
    "• С ответом на сообщение:\n    <i>/ban &lt;причина&gt;</i>\n• Без ответа:\n    <i>/ban @username &lt;причина&gt;</i>",
)
ERR_UNWARN = err_block(
    "Ошибка снятие варна",
    "• Не указано имя пользователя.\n    <i>Ответьте на сообщение пользователя\n    либо укажите @username.</i>\n"
    "• Не указано кол-во снятий варнов.\n    <i>({8})Укажите количество снятий варнов.</i>\n"
    "• Нет активных варнов.\n    <i>({8})У пользователя нет активных варнов.</i>",
    "• С ответом на сообщение:\n    <i>/unwarn (n)</i>\n• Без ответа:\n    <i>/unwarn (n) @username</i>",
)
ERR_UNBAN = err_block(
    "Ошибка снятие бана",
    "• Не указано имя пользователя.\n    <i>Ответьте на сообщение пользователя\n    либо укажите @username.</i>\n"
    "• Пользователь не забанен.\n    <i>({8})Пользователя не забанен.</i>",
    "• С ответом на сообщение:\n    <i>/unban</i>\n• Без ответа:\n    <i>/unban @username</i>",
)

RULES_LINE = "Пожалуйста ознакомьтесь с правилами сообщества HuBBlox. ({33})"


def command_args(msg: Message) -> list[str]:
    parts = (msg.text or msg.caption or "").split(maxsplit=1)
    return parts[1].split() if len(parts) > 1 else []


def parse_punish(msg: Message, with_count: bool):
    """-> (count|None, @token|None, reason)."""
    tokens = command_args(msg)
    count = None
    if with_count and tokens and tokens[0].isdigit():
        count = int(tokens.pop(0))
    token = None
    if not real_reply(msg) and tokens and tokens[0].startswith("@"):
        token = tokens.pop(0)
    return count, token, " ".join(tokens).strip()


async def in_group(msg: Message) -> bool:
    if msg.chat.type in ("group", "supergroup"):
        return True
    await reply(msg, "({8})Команда работает только в группе.")
    return False


async def mod_group(msg: Message) -> bool:
    """Команды наказаний работают в теме «Чат» основного чата и в теме «Чат» админ-чата."""
    if msg.chat.type not in ("group", "supergroup"):
        await reply(msg, "({8})Команда работает только в группе.")
        return False
    topic = topic_of(msg)
    if msg.chat.id == await main_chat() and topic in (TOPICS["chat"], TOPICS["buysell"]):
        return True
    if msg.chat.id == await admin_chat() and topic == TOPICS["mod_chat"]:
        return True
    await reply(msg, "({8})Эта команда работает только в темах «Чат» и «Купля-продажа».")
    return False


async def redact_zone(msg: Message) -> bool:
    """Редактор (эмодзи, правила, ссылки): только создатель — в теме «Редакт» админ-чата или в ЛС бота."""
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return False
    if msg.chat.type == "private":
        return True
    if msg.chat.id == await admin_chat():  # темы «Редакт» больше нет — работает в любой теме админ-чата и в личке
        return True
    await reply(msg, "({15})Эта команда работает только в личке с ботом (и в админ-чате).")
    return False


REMOVAL_TITLES = ("Снятие", "Разбан", "Варн истёк", "Апелляция")


async def log_action(title: str, actor_id: int, uid: int, uname, fname, reason: str | None, ident: str,
                     chat_id: int, msg_id: int | None, extra: str = "", bot_label: str = "DuoSup (автоварн)") -> None:
    """Запись в админ-чат: выдача варнов/банов -> тема 1722, снятие -> тема 1723 (в «Составе админ» только список админов)."""
    if actor_id == B().id:
        actor = bot_label
    else:
        row = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", actor_id)
        actor = mention(actor_id, row and row["username"], row and row["full_name"])
    text = (f"{e(21)} <b>{esc(title)}</b>\n<blockquote>Модератор: {actor}\n"
            f"Нарушитель: {mention(uid, uname, fname)}\n"
            + (f"Причина: {esc(reason)}\n" if reason else "") + extra +
            f"ID • <i>{esc(ident)}</i>\n{e(11)}{fmt_dt()}</blockquote>")
    url = msg_url(chat_id, msg_id) if msg_id else None
    if title.startswith(("Бан", "Разбан")):
        topic = "bans"          # баны и разбаны -> «Bans/unbans»
    elif title.startswith(("Снятие", "Варн истёк")):
        topic = "unwarn_log"    # снятие варнов -> «Снятие варнов»
    else:
        topic = "warn_log"      # выдача варнов -> «Варны»
    await admin_log(text, kb([btn("({26}) Перейти к сообщению", url=url)]) if url else None, topic)


def appeal_markup(items: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    rows = []
    for kind, number in items:
        label = "({10}) Подать апелляцию" if len(items) == 1 else f"({{10}}) Подать апелляцию {number}"
        url = f"https://t.me/{BOT_USERNAME}?start=appeal_{kind}_{number[1:]}"
        rows.append([btn(label, url=url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def warn_text(m: str, count: int, reason: str, numbers: list[str], ts: int | None, auto: bool) -> str:
    title = E("2.3.4.5.3.2.6.7") if auto else E("3.12.13.2.7_3.2.6.7")
    ids = ", ".join(numbers)
    body = (
        f"{title}\n<b>Выдан:</b> {m} ({count}/{MAX_WARNS})\n"
        f"<blockquote><b>Причина:</b> «{esc(reason)}»\n{SEP}\n{stages_block()}\n{SEP}\n"
        f"ID • <i>{ids}</i>"
    )
    if not auto:
        body += f"\n{e(11)}Время выдачи: {fmt_dt(ts)}"
    body += "</blockquote>"
    if not auto:
        body += f"\n{e(9)}<i>Апелляцию можно подать в течение {APPEAL_WARN_HOURS} часов с момента выдачи.</i>"
    return body


def ban_text(m: str, reason: str, number: str, ts: int | None) -> str:
    return (
        f"{E('3.12.13.2.7_18.2.7')}\n{m} получает бан\n"
        f"<blockquote>причина: {esc(reason)}\nID_BAN • <i>{number}</i>\n"
        f"{e(11)}Время выдачи: {fmt_dt(ts)}</blockquote>\n"
        f"Вы можете подать апелляцию в любое время. {e(11)}"
    )


async def escalate(msg: Message, actor_id: int, target_id: int, action: str, reason: str) -> None:
    """Админ пытается наказать равного/старшего — решает создатель."""
    row_id = await pool().fetchval(
        """INSERT INTO admin_punishment_requests
           (requester_id, target_id, action, reason, chat_id, source_message_id, created_at)
           VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id""",
        actor_id, target_id, action, reason, msg.chat.id, msg.message_id, now_ts(),
    )
    await reply(msg, f"{e(15)} <b>Вы не можете выдать наказание этому администратору.</b>\n"
                     f"<blockquote>Запрос отправлен создателю на рассмотрение.{e(17)}</blockquote>")
    actor = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", actor_id)
    target = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", target_id)
    a = mention(actor_id, actor and actor["username"], actor and actor["full_name"])
    t = mention(target_id, target and target["username"], target and target["full_name"])
    text = (
        f"<b>Требуется ваше решение</b> @{esc(CREATOR_USERNAME)}\n"
        f"Пожалуйста ознакомьтесь с ситуацией и примите нужные меры наказания, если они есть.\n"
        f"<blockquote>Инициатор: {a}\nНарушитель: {t}\nДействие: {esc(action)}\nПричина: {esc(reason)}</blockquote>"
    )
    url = msg_url(msg.chat.id, msg.message_id)
    rows = []
    if url:
        rows.append([btn("({34}) Перейти к сообщению", url=url)])
    rows.append([btn("Завершить дело ({20})", f"admdone_{row_id}")])
    await to_admin_chat("warn_log", text, InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("admdone_"))
async def admin_request_done(cb: CallbackQuery):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Решение доступно только создателю.", show_alert=True)
        return
    rid = int(cb.data.split("_")[1])
    await pool().execute("UPDATE admin_punishment_requests SET status='closed', decided_by=$2 WHERE id=$1",
                         rid, cb.from_user.id)
    try:
        await cb.message.edit_text(cb.message.html_text + f"\n\n{e(20)} <b>Дело завершено.</b>", reply_markup=None)
    except Exception:
        pass
    await cb.answer("Готово")


async def check_target(msg: Message, actor_id: int, target_id: int, action: str, reason: str, verb: str) -> bool:
    """Проверки: бот, сам себя, иерархия. True — можно продолжать."""
    if target_id == actor_id:
        await reply(msg, f"{e(14)}Нельзя {verb} самому себе.")
        return False
    a_rank, t_rank = await rank_of(actor_id), await rank_of(target_id)
    if actor_id != CREATOR_ID and t_rank > 0 and t_rank >= a_rank:
        await escalate(msg, actor_id, target_id, action, reason)
        return False
    return True


# --------------------------- ВАРН ---------------------------
async def give_warns(chat_id: int, user_id: int, n: int, reason: str, moderator_id: int, source_id: int | None):
    """-> (новый счётчик, [номера варнов], номер_бана|None, ошибка|None)."""
    async with lock_for("warn", user_id):
        p = pool()
        current = await get_warns(user_id)
        new = min(MAX_WARNS, current + n)
        numbers, ban_no = [], None
        async with p.acquire() as conn:
            async with conn.transaction():
                await conn.execute("INSERT INTO users (user_id) VALUES ($1) ON CONFLICT DO NOTHING", user_id)
                for _ in range(new - current):
                    number = num(await next_number(conn, "warn_counter"))
                    numbers.append(number)
                    await conn.execute(
                        """INSERT INTO warn_logs (user_id, warn_number, reason, moderator_id, chat_id, message_id, created_at, remaining)
                           VALUES ($1,$2,$3,$4,$5,$6,$7,$8)""",
                        user_id, number, reason, moderator_id, chat_id, source_id, now_ts(), WARN_TTL)
                await warn_reflow(conn, user_id, now_ts())  # новый варн: 7 суток, прежний замораживается
                await conn.execute("UPDATE users SET warns=$2 WHERE user_id=$1", user_id, new)
                if new >= MAX_WARNS:
                    ban_no = num(await next_number(conn, "ban_counter"))
                    await conn.execute(
                        """INSERT INTO ban_logs (user_id, ban_number, reason, moderator_id, chat_id, message_id, created_at)
                           VALUES ($1,$2,$3,$4,$5,$6,$7)""",
                        user_id, ban_no, "3.3 Достигнут лимит варнов (4/4)", moderator_id, chat_id, source_id, now_ts())
                    await conn.execute("UPDATE users SET banned=TRUE, ban_until=NULL WHERE user_id=$1", user_id)
        error = None
        if new >= 2:
            if await rank_of(user_id) > 0 and user_id != CREATOR_ID:
                await strip_admin(user_id)
            until = None
            if new == 2:
                until = datetime.now(timezone.utc) + timedelta(minutes=5)
            elif new == 3:
                until = datetime.now(timezone.utc) + timedelta(hours=24)
            error = await mute_everywhere(user_id, until)
        return new, numbers, ban_no, error


# ------------------ ПУНКТЫ ПРАВИЛ И УНИКАЛЬНЫЕ ОГРАНИЧЕНИЯ ------------------
WARN_RULES_KEY = "warn_rules"
RULE_POINT_RE = re.compile(r"^\s*Пункт\s+(\d+\.\d+)\b")
RULE_CATEGORY_RE = re.compile(r"^\s*Категория\s*№\s*\d+")
WARN_ARGS_RE = re.compile(r"\(\s*(\d+\.\d+(?:\s*[,;]\s*\d+\.\d+)*)\s*\)")
WARN_USAGE = "Формат: <code>/warn (1.1,2.3) комментарий</code> (ответом на сообщение или с @username)."
DUR_RE = re.compile(r"(\d+)\s*([а-яёa-z]+)", re.IGNORECASE)
MODE_LABEL = {"std": "Стандартный варн", "media": "Мут видео/фото",
              "voice_video": "Мут видео/голосовых сообщений", "stickers": "Мут стикеров и GIF"}
UNIQUE_ICON = {"std": "5447644880824181073", "reactions": "5337080053119336309", "media": "5210956306952758910",
               "voice_video": "5388632425314140043", "stickers": "5222444124698853913"}
LIGHT_ICON, EDIT_ICON = "5456140674028019486", "5395444784611480792"
WARN_NOTIFY_TOPICS = ("chat", "trades", "raids", "sea_events", "events", "trials")


class WarnRuleSt(StatesGroup):
    menu = State()      # меню правил (клавиатура)
    duration = State()  # ждём срок ограничения
    count = State()     # ждём количество стандартных варнов


def rule_sort_key(pid: str) -> tuple:
    return tuple(int(x) for x in pid.split("."))


async def warn_rules_cfg() -> dict:
    raw = await get_config(WARN_RULES_KEY)
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


async def warn_rules_save(cfg: dict) -> None:
    await set_config(WARN_RULES_KEY, json.dumps(cfg, ensure_ascii=False))


async def rules_source() -> tuple:
    """-> (версия, блоки правил, 'blocks' | 'text') из последней версии правил. Блоки None, если правил нет."""
    row = await pool().fetchrow("SELECT version, rule_text, is_html, blocks FROM rules ORDER BY created_at DESC LIMIT 1")
    if not row:
        return None, None, None
    if row["blocks"]:
        return row["version"], json.loads(row["blocks"]), "blocks"
    text = re.sub(r"<[^>]+>", "\n", row["rule_text"]) if row["is_html"] else row["rule_text"]
    lines = [html.unescape(x.strip()) for x in text.splitlines() if x.strip()]
    return row["version"], [{"type": "paragraph", "text": x} for x in lines], "text"


def rule_points(blocks: list) -> dict:
    """Пункты «Пункт X.Y»: {id: (первый блок, блок после конца)}. Конец пункта — следующий «Пункт» или «Категория №»."""
    heads = []
    for i, b in enumerate(blocks):
        first = _flatten_text(b).strip().split("\n")[0].strip()
        m = RULE_POINT_RE.match(first)
        if m:
            heads.append((m.group(1), i))
        elif RULE_CATEGORY_RE.match(first):
            heads.append((None, i))
    pts = {}
    for k, (pid, i) in enumerate(heads):
        if pid is None:
            continue
        end = heads[k + 1][1] if k + 1 < len(heads) else len(blocks)
        pts.setdefault(pid, (i, end))
    return pts


def parse_minutes(text: str) -> int | None:
    """«5 минут», «5 часов», «5 дней», «2 недели» -> минуты. Больше года или непонятно — None."""
    m = DUR_RE.search(text or "")
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    if unit.startswith("мин"):
        mult = 1
    elif unit.startswith("ч"):
        mult = 60
    elif unit.startswith("д") or unit.startswith("сут"):
        mult = 1440
    elif unit.startswith("нед"):
        mult = 10080
    else:
        return None
    minutes = n * mult
    return minutes if 1 <= minutes <= 365 * 1440 else None


def human_minutes(m: int) -> str:
    if m % 1440 == 0:
        return f"{m // 1440} дн."
    if m % 60 == 0:
        return f"{m // 60} ч."
    return f"{m} мин."


def punish_desc(c: dict | None) -> str:
    mode = (c or {}).get("mode", "std")
    if mode == "std":
        n = int((c or {}).get("warns", 1))
        return "стандартный варн" if n == 1 else f"стандартный варн ×{n}"
    return f"{MODE_LABEL[mode].lower()} на {human_minutes(int(c['minutes']))}"


WR_UK_LABELS = {"Стандартный варн": "std", "Мут видео/фото": "media",
                "Мут видео/голосовых сообщений": "voice_video", "Стикеров и GIF": "stickers"}


def wr_kb_main(pts: dict) -> ReplyKeyboardMarkup:
    ids = sorted(pts, key=rule_sort_key)
    rows = [[rb(f"Пункт {pid}", "pin") for pid in ids[i:i + 2]] for i in range(0, len(ids), 2)]
    rows.append([rb("Назад", "back2", "danger")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def wr_kb_point() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[rb("Уникальное ограничение", "light")],
                                         [rb("Редактировать пункт", "pencil")],
                                         [rb("Назад", "back2", "danger")]],
                               resize_keyboard=True, is_persistent=True)


def wr_kb_uk(pid: str, cfg: dict) -> ReplyKeyboardMarkup:
    """Уникальные ограничения. Активное — зелёное (style=success), одновременно активно только одно."""
    active = (cfg.get(pid) or {}).get("mode", "std")

    def b(mode: str, label: str, icon: str) -> KeyboardButton:
        return rb(label, icon, "success" if active == mode else None)

    rows = [[b("std", "Стандартный варн", "warn")],
            [rb("Мут реакций", "react")],
            [b("media", "Мут видео/фото", "photo")],
            [b("voice_video", "Мут видео/голосовых сообщений", "voice")],
            [b("stickers", "Стикеров и GIF", "sticker")],
            [rb("Апелляция", "appeal", "success" if appeal_allowed(cfg, pid) else "danger")],
            [rb("Назад", "back2", "danger")]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def appeal_allowed(cfg: dict, pid: str) -> bool:
    return bool((cfg.get(pid) or {}).get("appeal", True))


def warns_for(cfg: dict, pid: str) -> int:
    """Сколько варнов выдаёт пункт: стандартный — заданное количество, уникальный — один."""
    c = cfg.get(pid) or {}
    return int(c.get("warns", 1)) if c.get("mode", "std") == "std" else 1


def wr_point_text(pid: str, cfg: dict) -> str:
    return f"<b>Пункт {pid}</b>\nНаказание: {esc(punish_desc(cfg.get(pid)))}"


def wr_uk_text(pid: str, cfg: dict) -> str:
    appeal = "можно" if appeal_allowed(cfg, pid) else "нельзя"
    return (f"<b>Пункт {pid}</b>\nНаказание: {esc(punish_desc(cfg.get(pid)))}\n"
            f"Апелляция на этот пункт: {appeal}")


def rules_with_notes(blocks: list, cfg: dict) -> list:
    """Правила с отметкой о наказании под каждым пунктом, у которого оно не стандартное."""
    out = list(blocks)
    pts = rule_points(blocks)
    for pid, (_, end) in sorted(pts.items(), key=lambda kv: kv[1][1], reverse=True):
        c = cfg.get(pid)
        if not c or (c.get("mode", "std") == "std" and int(c.get("warns", 1)) == 1):
            continue
        note = {"type": "paragraph", "text": [{"type": "bold", "text": "⚡ Наказание: "}, punish_desc(c)]}
        out.insert(end, note)
    return out


async def apply_rule_change(pid: str) -> str:
    """После смены наказания: обновить пост с правилами и уведомить темы."""
    cfg = await warn_rules_cfg()
    version, blocks, kind = await rules_source()
    notes = []
    if kind == "blocks" and version:
        ok = await publish_rules_blocks(version, rules_with_notes(blocks, cfg), None)
        notes.append("пост с правилами обновлён" if ok else "пост с правилами не обновлён")
    else:
        notes.append("правила не в Rich-формате, пост не обновлён")
    chat_id = await main_chat()
    text = f"({{25}}) <b>Наказание по пункту {esc(pid)} изменено</b>: {esc(punish_desc(cfg.get(pid)))}"
    sent = 0
    for key in WARN_NOTIFY_TOPICS:
        try:
            await B().send_message(chat_id, R(text), message_thread_id=thread(TOPICS[key]))
            sent += 1
        except Exception as exc:
            LOG.warning("уведомление темы %s не отправлено: %s", key, exc)
    return f"{'; '.join(notes)}. Уведомлено тем: {sent} из {len(WARN_NOTIFY_TOPICS)}."


@dp.message(Command("warnrule"))
async def warnrule_cmd(msg: Message, state: FSMContext):
    if not private_creator(msg):
        await reply(msg, "({15})Команда доступна только создателю, в личке с ботом.")
        return
    version, blocks, kind = await rules_source()
    pts = rule_points(blocks) if blocks else {}
    if not pts:
        await reply(msg, "({8})Не нашёл пунктов «Пункт X.Y» в правилах. Сначала опубликуйте правила.")
        return
    await state.set_state(WarnRuleSt.menu)
    await state.update_data(view="main", pid=None)
    await say(msg, f"<b>Наказания по правилам</b>\nНайдено пунктов: {len(pts)}\nВыберите пункт:", wr_kb_main(pts))


async def send_point_copy(chat_id: int, blocks: list, kind: str, s: int, e_: int) -> None:
    """Пункт правил как есть: Rich-блоки, без остальных пунктов."""
    if kind == "blocks":
        await send_rich_blocks(chat_id, rich_to_input(blocks[s:e_]))
    else:
        await B().send_message(chat_id, R(esc("\n".join(_flatten_text(b) for b in blocks[s:e_]))))


@dp.message(WarnRuleSt.menu, F.func(lambda m: bool(m.text) and not m.text.startswith("/")))
async def warnrule_menu(msg: Message, state: FSMContext):
    if not private_creator(msg):
        return
    text = msg.text.strip()
    data = await state.get_data()
    view, pid = data.get("view", "main"), data.get("pid")
    cfg = await warn_rules_cfg()
    version, blocks, kind = await rules_source()
    pts = rule_points(blocks) if blocks else {}

    if text == "Назад":
        if view == "uk":
            await state.update_data(view="point")
            await say(msg, wr_point_text(pid, cfg), wr_kb_point())
        elif view == "point":
            await state.update_data(view="main", pid=None)
            await say(msg, f"<b>Наказания по правилам</b>\nНайдено пунктов: {len(pts)}\nВыберите пункт:", wr_kb_main(pts))
        else:
            await state.clear()
            await say(msg, "Меню правил закрыто.", reply_menu(1))
        return

    if view == "main":
        if text.startswith("Пункт "):
            p = text[len("Пункт "):].strip()
            if p in pts:
                s0, e0 = pts[p]
                await send_point_copy(msg.chat.id, blocks, kind, s0, e0)
                await state.update_data(view="point", pid=p)
                await say(msg, wr_point_text(p, cfg), wr_kb_point())
                return
        await say(msg, "Выберите пункт кнопкой.", wr_kb_main(pts))
        return

    if view == "point":
        if text == "Уникальное ограничение":
            await state.update_data(view="uk")
            await say(msg, wr_uk_text(pid, cfg), wr_kb_uk(pid, cfg))
        elif text == "Редактировать пункт":
            await say(msg, "Чтобы изменить текст пункта, отредактируйте правила и опубликуйте их заново.", wr_kb_point())
        else:
            await say(msg, wr_point_text(pid, cfg), wr_kb_point())
        return

    if view == "uk":
        if text == "Апелляция":
            old = cfg.get(pid) or {"mode": "std"}
            cfg[pid] = {**old, "appeal": not appeal_allowed(cfg, pid)}
            await warn_rules_save(cfg)
            await say(msg, wr_uk_text(pid, cfg), wr_kb_uk(pid, cfg))
        elif text == "Мут реакций":
            await say(msg, "Мут реакций недоступен: Telegram не даёт ботам запрещать реакции отдельным участникам.",
                      wr_kb_uk(pid, cfg))
        elif text in WR_UK_LABELS:
            mode = WR_UK_LABELS[text]
            if mode == "std":
                await state.set_state(WarnRuleSt.count)
                await say(msg, f"Сколько стандартных варнов выдавать за этот пункт? Напишите число от 1 до {MAX_WARNS}.",
                          wr_kb_uk(pid, cfg))
            else:
                await state.set_state(WarnRuleSt.duration)
                await state.update_data(mode=mode)
                await say(msg, "Напишите срок действия ограничения, например: 5 минут, 5 часов, 5 дней.",
                          wr_kb_uk(pid, cfg))
        else:
            await say(msg, wr_uk_text(pid, cfg), wr_kb_uk(pid, cfg))


@dp.message(WarnRuleSt.count, F.func(lambda m: bool(m.text) and not m.text.startswith("/")))
async def warnrule_count(msg: Message, state: FSMContext):
    if not private_creator(msg):
        return
    pid = (await state.get_data()).get("pid")
    cfg = await warn_rules_cfg()
    if msg.text.strip() == "Назад":
        await state.set_state(WarnRuleSt.menu)
        await state.update_data(view="uk")
        await say(msg, wr_uk_text(pid, cfg), wr_kb_uk(pid, cfg))
        return
    m = re.fullmatch(r"\s*(\d+)\s*", msg.text)
    n = int(m.group(1)) if m else 0
    if not 1 <= n <= MAX_WARNS:
        await reply(msg, f"({{8}})Напишите число от 1 до {MAX_WARNS}.")
        return
    cfg[pid] = {"mode": "std", "warns": n, "appeal": appeal_allowed(cfg, pid)}
    await warn_rules_save(cfg)
    await state.set_state(WarnRuleSt.menu)
    await state.update_data(view="uk")
    summary = await apply_rule_change(pid)
    await say(msg, f"{wr_uk_text(pid, cfg)}\n\nСохранено: {esc(punish_desc(cfg[pid]))}. {esc(summary)}",
              wr_kb_uk(pid, cfg))


@dp.message(WarnRuleSt.duration, F.func(lambda m: bool(m.text) and not m.text.startswith("/")))
async def warnrule_duration(msg: Message, state: FSMContext):
    if not private_creator(msg):
        return
    data = await state.get_data()
    pid, mode = data.get("pid"), data.get("mode")
    cfg = await warn_rules_cfg()
    if msg.text.strip() == "Назад":
        await state.set_state(WarnRuleSt.menu)
        await state.update_data(view="uk")
        await say(msg, wr_uk_text(pid, cfg), wr_kb_uk(pid, cfg))
        return
    minutes = parse_minutes(msg.text)
    if not minutes:
        await reply(msg, "({8})Не понял срок. Напишите, например: 5 минут, 5 часов, 5 дней.")
        return
    cfg[pid] = {"mode": mode, "minutes": minutes}
    await warn_rules_save(cfg)
    await state.set_state(WarnRuleSt.menu)
    await state.update_data(view="uk", mode=None)
    summary = await apply_rule_change(pid)
    await say(msg, f"{wr_uk_text(pid, cfg)}\n\nСохранено: {esc(punish_desc(cfg[pid]))}. {esc(summary)}",
              wr_kb_uk(pid, cfg))


async def apply_unique_restriction(uid: int, mode: str, minutes: int, ladder_count: int) -> tuple:
    """Ограничение в основном и админ-чате на срок. -> (до_какого_времени|None, ошибка|None)."""
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    perms = {k: True for k in ("can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
                               "can_send_videos", "can_send_video_notes", "can_send_voice_notes", "can_send_polls",
                               "can_send_other_messages", "can_add_web_page_previews", "can_invite_users")}
    if mode == "media":
        perms.update(can_send_photos=False, can_send_videos=False)
    elif mode == "voice_video":
        perms.update(can_send_videos=False, can_send_video_notes=False, can_send_voice_notes=False)
    elif mode == "stickers":
        perms["can_send_other_messages"] = False
    if ladder_count >= 2:  # уже есть мут за варны: не снимаем его раньше срока
        perms["can_send_messages"] = False
        ladder = datetime.now(timezone.utc) + (timedelta(hours=24) if ladder_count >= 3 else timedelta(minutes=5))
        until = max(until, ladder)
    ok, error = False, None
    for chat_id in await target_chats():
        try:
            await B().restrict_chat_member(chat_id, uid, permissions=ChatPermissions(**perms), until_date=until)
            ok = True
        except Exception as exc:
            error = str(exc)
    return (until if ok else None), (None if ok else error)


@dp.message(Command("warn"))
async def warn_cmd(msg: Message):
    if not await mod_group(msg) or not msg.from_user:
        return
    actor = msg.from_user.id
    if not await can_use(actor, "warn", 1):
        await reply(msg, "({15})У вас недостаточно прав")
        return
    raw = msg.text or msg.caption or ""
    m = WARN_ARGS_RE.search(raw)
    if not m:
        await reply(msg, WARN_USAGE)
        return
    points = list(dict.fromkeys(x.strip() for x in re.split(r"[,;]", m.group(1)) if x.strip()))
    rest = raw[m.end():].strip()
    token = None
    parts = rest.split(maxsplit=1)
    if parts and real_reply(msg) is None and (parts[0].startswith("@") or parts[0].isdigit()):
        token = parts[0]
        rest = parts[1] if len(parts) > 1 else ""
    comment = rest.strip()
    target = await resolve_target(msg, token)
    if target == "bot":
        await reply(msg, "({14})Нельзя наказать бота.")
        return
    if target is None:
        await reply(msg, WARN_USAGE)
        return
    if not comment:
        await reply(msg, "({8})Укажите комментарий: обоснование варна обязательно.")
        return
    if len(comment) > MAX_REASON:
        await reply(msg, f"{e(8)}Комментарий слишком длинный (максимум {MAX_REASON} символов).")
        return
    version, blocks, kind = await rules_source()
    pts = rule_points(blocks) if blocks else {}
    unknown = [x for x in points if x not in pts]
    if unknown:
        await reply(msg, f"({{8}})Таких пунктов нет в правилах: {esc(', '.join(unknown))}.")
        return
    uid, uname, fname = target
    if not await check_target(msg, actor, uid, f"/warn ({', '.join(points)})", comment, "выдать варн"):
        return
    cfg = await warn_rules_cfg()
    count = sum(warns_for(cfg, pid) for pid in points)
    cap = await max_warns_for(actor)
    if count > cap:
        await reply(msg, f"{e(8)}За один раз можно выдать не больше {cap} варн(ов).")
        return
    if await is_banned(uid):
        await reply(msg, f"{e(8)} Пользователь уже забанен.")
        return
    current = await get_warns(uid)
    if current + count > MAX_WARNS:
        await reply(msg, f"{e(8)}У пользователя уже {current}/{MAX_WARNS} варнов — можно выдать ещё не более {MAX_WARNS - current}.")
        return
    if current + count > cap:
        await reply(msg, f"{e(15)}У вас недостаточно прав.\nВы не можете довести пользователя до бана (4/4).")
        return
    banned = False
    for pid in sorted(points, key=rule_sort_key):
        c = cfg.get(pid) or {"mode": "std"}
        unique = c.get("mode", "std") != "std"
        for _ in range(warns_for(cfg, pid)):
            reason = f"Пункт {pid}: {comment}"
            new, numbers, ban_no, error = await give_warns(msg.chat.id, uid, 1, reason, actor, msg.message_id)
            extra = ""
            if unique and not ban_no:
                until, rerr = await apply_unique_restriction(uid, c["mode"], int(c["minutes"]), new)
                if until:
                    extra = (f"\n{e(25)} Ограничение по пункту {pid}: {esc(punish_desc(c))}, "
                             f"до {until.astimezone(MSK).strftime('%d.%m %H:%M')} МСК")
                elif rerr:
                    extra = f"\n{e(8)}Ограничение не применилось: <i>{esc(rerr)}</i>"
            items = [("warn", n) for n in numbers] if appeal_allowed(cfg, pid) else []
            await reply(msg, warn_text(mention(uid, uname, fname), new, reason, numbers, None, False) + extra,
                        appeal_markup(items) if items else None)
            await log_action(f"Варн {new}/{MAX_WARNS}", actor, uid, uname, fname, reason, ", ".join(numbers),
                             msg.chat.id, msg.message_id)
            if ban_no:
                await log_action("Бан (лимит варнов 4/4)", actor, uid, uname, fname,
                                 "3.3 Достигнут лимит варнов (4/4)", ban_no, msg.chat.id, msg.message_id)
                await say(msg, ban_text(mention(uid, uname, fname), "3.3 Достигнут лимит варнов (4/4)", ban_no, None),
                          appeal_markup([("ban", ban_no)]))
                banned = True
                break
            if error:
                await say(msg, f"{e(8)}Не удалось применить ограничение в Telegram: <i>{esc(error)}</i>\n"
                               "Проверьте, что бот — администратор с правом блокировки.")
        if banned:
            break


@dp.message(Command("new2027year"))
async def new2027_cmd(msg: Message):
    """Одноразовая команда, только создатель: 24 часа на титул «Новый 2027 год» для всех, кто напишет в чат."""
    global _NY_UNTIL
    if not msg.from_user or msg.from_user.id != CREATOR_ID or not await mod_group(msg):
        await reply(msg, "({15})Эту команду может использовать только создатель, в основном чате.")
        return
    if await get_config("ny2027_started"):
        await reply(msg, "({8})Эта команда одноразовая: окно уже запускалось.")
        return
    now = now_ts()
    until = now + 24 * 3600
    await set_config("ny2027_started", str(now))
    await set_config("ny2027_until", str(until))
    _NY_UNTIL = until
    if await game_give(CREATOR_ID, "title", NY_TITLE_KEY):  # создатель — первый
        await game_give(CREATOR_ID, *NY_GIFT)
    await reply(msg, f"({{20}})Создатель получил титул «{NY_TITLE_NAME}» первым.\n"
                     f"Окно открыто на 24 часа — до {datetime.fromtimestamp(until, MSK):%d.%m %H:%M} МСК. "
                     f"Каждый, кто напишет в чат, получит титул один раз и навсегда.")


# ---------------------------- БАН ----------------------------
async def give_ban(chat_id: int, user_id: int, reason: str, moderator_id: int, source_id: int | None):
    async with lock_for("ban", user_id):
        if await is_banned(user_id):
            return None, None
        if await rank_of(user_id) > 0 and user_id != CREATOR_ID:
            await strip_admin(user_id)
        async with pool().acquire() as conn:
            async with conn.transaction():
                await conn.execute("INSERT INTO users (user_id) VALUES ($1) ON CONFLICT DO NOTHING", user_id)
                number = num(await next_number(conn, "ban_counter"))
                await conn.execute(
                    """INSERT INTO ban_logs (user_id, ban_number, reason, moderator_id, chat_id, message_id, created_at)
                       VALUES ($1,$2,$3,$4,$5,$6,$7)""",
                    user_id, number, reason, moderator_id, chat_id, source_id, now_ts())
                await conn.execute("UPDATE users SET banned=TRUE, ban_until=NULL WHERE user_id=$1", user_id)
        return number, await mute_everywhere(user_id, None)


@dp.message(Command("ban"))
async def ban_cmd(msg: Message):
    if not await mod_group(msg) or not msg.from_user:
        return
    actor = msg.from_user.id
    if not await can_use(actor, "ban", 1):
        await reply(msg, "({15})У вас недостаточно прав")
        return
    _, token, reason = parse_punish(msg, False)
    target = await resolve_target(msg, token)
    if target == "bot":
        await reply(msg, "({14})Нельзя наказать бота.")
        return
    if target is None or not reason:
        await reply(msg, ERR_BAN)
        return
    uid, uname, fname = target
    if len(reason) > MAX_REASON:
        await reply(msg, f"{e(8)}Причина слишком длинная (максимум {MAX_REASON} символов).")
        return
    if not await check_target(msg, actor, uid, "/ban", reason, "забанить") :
        return
    if await is_banned(uid):
        await reply(msg, f"{e(8)} Пользователь уже забанен.")
        return
    number, error = await give_ban(msg.chat.id, uid, reason, actor, msg.message_id)
    if not number:
        await reply(msg, f"{e(8)} Пользователь уже забанен.")
        return
    m = mention(uid, uname, fname)
    await reply(msg, ban_text(m, reason, number, None), appeal_markup([("ban", number)]))
    await log_action("Бан", actor, uid, uname, fname, reason, number, msg.chat.id, msg.message_id)
    await dm(uid, ban_text("Вы", reason, number, None).replace("Вы получает бан", "Вы получили бан"),
             appeal_markup([("ban", number)]))
    if error:
        await say(msg, f"{e(8)}Не удалось применить ограничение в Telegram: <i>{esc(error)}</i>")


# --------------------------- UNWARN ---------------------------
@dp.message(Command("unwarn"))
async def unwarn_cmd(msg: Message):
    if not await mod_group(msg) or not msg.from_user:
        return
    actor = msg.from_user.id
    if not await can_use(actor, "unwarn", 2):
        await reply(msg, "({15})У вас недостаточно прав для снятия варнов.")
        return
    count, token, _ = parse_punish(msg, True)
    target = await resolve_target(msg, token)
    if target is None or target == "bot" or not count:
        await reply(msg, ERR_UNWARN)
        return
    uid, uname, fname = target
    async with lock_for("warn", uid):
        if actor == CREATOR_ID:
            rows = await pool().fetch(
                "SELECT id FROM warn_logs WHERE user_id=$1 AND is_active ORDER BY id DESC LIMIT $2", uid, count)
        else:  # автоварны (их выдаёт сам бот) главные админы снять не могут
            rows = await pool().fetch(
                "SELECT id FROM warn_logs WHERE user_id=$1 AND is_active AND moderator_id<>$3 "
                "ORDER BY id DESC LIMIT $2", uid, count, B().id)
        if not rows:
            if actor != CREATOR_ID and await pool().fetchval(
                    "SELECT 1 FROM warn_logs WHERE user_id=$1 AND is_active AND moderator_id=$2 LIMIT 1", uid, B().id):
                await reply(msg, "({15})Варны, выданные автоматически (автоварн), может снять только создатель.")
                return
            await reply(msg, ERR_UNWARN)
            return
        removed = len(rows)
        async with pool().acquire() as conn:
            async with conn.transaction():
                await conn.execute("UPDATE warn_logs SET is_active=FALSE, removed_at=$2, removed_reason='unwarn' "
                                   "WHERE id = ANY($1::bigint[])", [r["id"] for r in rows], now_ts())
                await warn_reflow(conn, uid, now_ts())  # предыдущий варн размораживается
                left = await conn.fetchval(
                    "UPDATE users SET warns=GREATEST(warns-$2,0) WHERE user_id=$1 RETURNING warns", uid, removed)
                number = num(await next_number(conn, "unwarn_counter"))
                await conn.execute(
                    """INSERT INTO unwarn_logs (user_id, unwarn_number, moderator_id, chat_id, message_id, created_at)
                       VALUES ($1,$2,$3,$4,$5,$6)""", uid, number, actor, msg.chat.id, msg.message_id, now_ts())
    if left is not None and left < 2 and not await is_banned(uid):
        await unmute_everywhere(uid)
    await log_action("Снятие варнов", actor, uid, uname, fname, None, number, msg.chat.id, msg.message_id,
                     extra=f"Снято: {removed} • Осталось: {left}/{MAX_WARNS}\n")
    await reply(msg, (
        f"{E('31.7.32.4_3.2.6.7')}\nС пользователя {mention(uid, uname, fname)}\n"
        f"<blockquote>Количество снятых варнов: {removed}\nОсталось варнов: {left}/{MAX_WARNS}\n"
        f"ID • <i>{number}</i>\n{SEP}\n{RULES_LINE}</blockquote>"))


# --------------------------- UNBAN ---------------------------
@dp.message(Command("unban"))
async def unban_cmd(msg: Message):
    if not await mod_group(msg) or not msg.from_user:
        return
    actor = msg.from_user.id
    if not await can_use(actor, "unban", 2):
        await reply(msg, "({15})У вас недостаточно прав для разбана.")
        return
    _, token, _ = parse_punish(msg, False)
    target = await resolve_target(msg, token)
    if target is None or target == "bot":
        await reply(msg, ERR_UNBAN)
        return
    uid, uname, fname = target
    async with lock_for("ban", uid):
        if not await is_banned(uid):
            await reply(msg, ERR_UNBAN)
            return
        async with pool().acquire() as conn:
            async with conn.transaction():
                await conn.execute("UPDATE users SET banned=FALSE, ban_until=NULL, warns=0 WHERE user_id=$1", uid)
                await conn.execute("UPDATE warn_logs SET is_active=FALSE, removed_at=$2, removed_reason='unban' "
                                   "WHERE user_id=$1 AND is_active", uid, now_ts())
                number = num(await next_number(conn, "unban_counter"))
                await conn.execute(
                    """INSERT INTO unban_logs (user_id, unban_number, moderator_id, chat_id, message_id, created_at)
                       VALUES ($1,$2,$3,$4,$5,$6)""", uid, number, actor, msg.chat.id, msg.message_id, now_ts())
    for chat_id in await target_chats():
        try:
            await B().unban_chat_member(chat_id, uid, only_if_banned=True)
        except Exception:
            pass
    await unmute_everywhere(uid)
    await log_action("Разбан", actor, uid, uname, fname, None, number, msg.chat.id, msg.message_id)
    await reply(msg, (
        f"{E('31.7.32.4_18.2.7')}\nС пользователя {mention(uid, uname, fname)}\n"
        f"<blockquote>ID • <i>{number}</i>\n{SEP}\n{RULES_LINE}</blockquote>"))


# --------------------------- АВТОВАРН ---------------------------
URL_RE = re.compile(
    r"(?i)(?:https?://|www\.|t\.me/|telegram\.me/)[^\s<>]+|"
    r"\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:com|net|org|ru|io|gg|me|xyz|tk|ly|info|site|online|club|app|"
    r"dev|co|tv|to|cc|ws|link|click|top|pro|fun|live)\b(?:/[^\s]*)?"
)


def normalize_link(value: str) -> str:
    v = value.strip().lower()
    v = re.sub(r"^https?://", "", v)
    v = re.sub(r"^www\.", "", v)
    v = v.replace("telegram.me/", "t.me/")
    return v.rstrip("/.,;:!?)")


def extract_links(msg: Message) -> list[str]:
    text = msg.text or msg.caption or ""
    entities = msg.entities or msg.caption_entities or []
    found = []
    for ent in entities:
        if ent.type == "text_link" and ent.url:
            found.append(ent.url)
        elif ent.type == "url":
            found.append(text[ent.offset: ent.offset + ent.length])
    found += URL_RE.findall(text)
    return [normalize_link(x) for x in found if x]


async def whitelisted(link_norm: str) -> bool:
    rows = await pool().fetch("SELECT value FROM link_whitelist")
    host = link_norm.split("/")[0]
    for r in rows:
        entry = normalize_link(r["value"])
        if not entry:
            continue
        if "/" in entry:
            if link_norm.startswith(entry):
                return True
        elif host == entry or host.endswith("." + entry):
            return True
    return False


async def autowarn_handler(msg: Message) -> None:
    user = msg.from_user
    if not user or user.is_bot or msg.sender_chat or msg.chat.id != await main_chat():
        return
    # Не прошёл проверку «Я не бот» — сообщение удаляем и просим подтвердиться.
    if await rank_of(user.id) == 0:
        row = await user_row(user.id)
        if not (row and row["verified"]) and not await is_tg_admin(msg.chat.id, user.id):
            try:
                await msg.delete()
            except Exception:
                pass
            await start_verification(msg.chat.id, user, on_write=True, topic=topic_of(msg))
            return
    if not (msg.text or msg.caption):
        return
    links = extract_links(msg)
    if not links or await rank_of(user.id) > 0:
        return
    for item in links:
        if not await whitelisted(item):
            break
    else:
        return
    if await is_banned(user.id):
        return
    await auto_warn(msg, "3.1 Запрещенные ссылки")


# ----------------------- БЕЛЫЙ СПИСОК ССЫЛОК -----------------------
@dp.message(Command("redact"))
async def redact_cmd(msg: Message):
    if not await redact_zone(msg):
        return
    await reply(msg, "({21})<b>Редактор</b>\n<blockquote>/redact_add &lt;домен или t.me/путь&gt; — добавить в белый список\n"
                     "/redact_del &lt;домен&gt; — убрать\n/links — показать белый список\n"
                     "/setrules — изменить текст правил (создатель)</blockquote>")


@dp.message(Command("redact_add"))
async def redact_add(msg: Message):
    if not await redact_zone(msg):
        return
    args = command_args(msg)
    if not args:
        await reply(msg, "({8})Укажите домен: <i>/redact_add roblox.com</i>")
        return
    value = normalize_link(args[0])
    await pool().execute("INSERT INTO link_whitelist (value, created_at) VALUES ($1,$2) ON CONFLICT DO NOTHING", value, now_ts())
    await reply(msg, f"({{20}})В белый список добавлено: <code>{esc(value)}</code>")


@dp.message(Command("redact_del"))
async def redact_del(msg: Message):
    if not await redact_zone(msg):
        return
    args = command_args(msg)
    if not args:
        await reply(msg, "({8})Укажите домен: <i>/redact_del roblox.com</i>")
        return
    value = normalize_link(args[0])
    res = await pool().execute("DELETE FROM link_whitelist WHERE value=$1", value)
    await reply(msg, "({20})Удалено." if res.endswith("1") else "({8})Такой записи нет.")


@dp.message(Command("links"))
async def links_cmd(msg: Message):
    if not await redact_zone(msg):
        return
    rows = await pool().fetch("SELECT value FROM link_whitelist ORDER BY value")
    body = "\n".join(f"• <code>{esc(r['value'])}</code>" for r in rows) or "Список пуст — запрещены все ссылки."
    await reply(msg, f"({{26}})<b>Белый список ссылок</b>\n{body}")


# ============================ ПРИВЯЗКА ЧАТОВ ============================
def generate_code() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(5))


@dp.message(Command("link_hublox"))
async def link_hublox(msg: Message):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})Связывать чаты может только создатель.")
        return
    if msg.chat.type not in ("group", "supergroup"):
        await reply(msg, "({8})Команда работает только в группе.")
        return
    if await admin_chat():
        await reply(msg, "({8})Чаты уже связаны. Чтобы связать заново — /unlink_chats.")
        return
    code = generate_code()
    await set_config("link_code", code)
    await set_config("hublox_id", msg.chat.id)
    await reply(msg, f"({{26}})<b>Код:</b>\n<code>{code}</code>\n\nВ административном чате выполните:\n<code>/link_hubsup {code}</code>")


@dp.message(Command("link_hubsup"))
async def link_hubsup(msg: Message):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})Связывать чаты может только создатель.")
        return
    if msg.chat.type not in ("group", "supergroup"):
        await reply(msg, "({8})Команда работает только в группе.")
        return
    if await admin_chat():
        await reply(msg, "({8})Чаты уже связаны.")
        return
    if not await main_chat():
        await reply(msg, "({8})Сначала выполните /link_hublox в основном чате.")
        return
    args = command_args(msg)
    saved = await get_config("link_code")
    if not args or not saved or not secrets.compare_digest(args[0], saved):
        await reply(msg, "({14})Неверный или устаревший код.")
        return
    await set_config("hubsup_id", msg.chat.id)
    await set_config("link_code", "")
    await reply(msg, "({20})Административный чат связан с HuBBlox.")
    try:
        await B().send_message(await main_chat(), R("({26}) <b>Административный чат связан.</b> Бот готов к работе."))
    except Exception:
        pass
    await refresh_admin_list()


@dp.message(Command("unlink_chats"))
async def unlink_chats(msg: Message):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        return
    for key in ("hublox_id", "hubsup_id", "link_code"):
        await set_config(key, "")
    await reply(msg, "({20})Привязка чатов сброшена. Свяжите заново: /link_hublox")


# ======================== СОСТАВ АДМИНИСТРАЦИИ ========================
async def build_admin_list() -> str:
    rows = await pool().fetch(
        """SELECT m.user_id, m.username, m.level, k.full_name FROM moderators m
           LEFT JOIN known_users k ON k.user_id = m.user_id WHERE m.level>0 ORDER BY m.level DESC, m.user_id""")
    groups: dict[int, list[str]] = {3: [], 2: [], 1: []}
    for r in rows:
        groups[rank_from_level(int(r["level"]))].append(mention(r["user_id"], r["username"], r["full_name"]))
    uniques = await pool().fetch(
        """SELECT u.user_id, u.username, u.role, k.full_name FROM unique_roles u
           LEFT JOIN known_users k ON k.user_id = u.user_id ORDER BY u.created_at""")
    out = [f"{e(21)} <b>Состав администрации</b>", SEP, f"{TAG_SUFFIX[2]} - Главный админ\n{TAG_SUFFIX[1]} - Админ", SEP]
    if groups[3]:
        out.append(f"{e(29)} <b>Создатель</b>\n" + "\n".join(groups[3]))
    if groups[2]:
        out.append(f"{e(30)} <b>Главные админы</b>\n" + "\n".join(groups[2]))
    if groups[1]:
        out.append(f"{e(28)} <b>Админы</b>\n" + "\n".join(groups[1]))
    if uniques:
        out.append(f"{e(75)} <b>Уникальные роли</b>\n" + "\n".join(
            f"{mention(u['user_id'], u['username'], u['full_name'])} — {esc(u['role'])}" for u in uniques))
    return "\n\n".join(out)


async def refresh_admin_list() -> None:
    text = await build_admin_list()
    for chat_id in await target_chats():
        key = f"adminlist_{chat_id}"
        saved = await get_config(key)
        try:
            if saved:
                await B().edit_message_text(text, chat_id=chat_id, message_id=int(saved))
                continue
        except Exception as exc:
            if "not modified" in str(exc).lower():
                continue
        try:
            topic = TOPICS["admins2"] if chat_id == await admin_chat() else TOPICS["modlist_main"]
            sent = await B().send_message(chat_id, text, message_thread_id=thread(topic))
            await set_config(key, sent.message_id)
        except Exception:
            LOG.warning("admin list send failed for %s", chat_id)


@dp.message(Command("admins"))
async def admins_cmd(msg: Message):
    await reply(msg, await build_admin_list())


def item_sources(kind: str, key: str) -> list[str]:
    """Как получить предмет — из правил игры (гача, заявки, достижения, крафт)."""
    out = []
    if kind == "fruit":
        out.append(f"🎰 Гача: раз в 2 часа, шанс {GD.GACHA_CHANCE.get(key, 0):g}%")
        if key in GD.SHOP:
            out.append(f"💎 Магазин: {GD.SHOP[key]:g} Gram (Permanent)")
    for ev, drops in GD.DROPS.items():
        for k, ky, lo, hi in drops:
            if (k, ky) == (kind, key):
                out.append(f"🗺 Заявка «{EVENT_NAMES.get(ev, ev)}»: шанс {lo}–{hi}% у помощника")
    for ev, items in GROUP_EV.items():
        if any(g_key == key for _g_ev, g_key in items):
            out.append(f"🗺 Заявка «{EVENT_NAMES.get(ev, ev)}»: группа от {GROUP_MIN} человек, "
                       f"шанс {int(GROUP_CHANCE * 100)}% — выпадает всей группе")
    for a in GD.ACHIEVEMENTS:
        if tuple(a["reward"]) == (kind, key):
            out.append(f"🏆 Достижение: {a['name']} — {GD.COUNTER_RU.get(a['counter'], a['counter'])}: {a['goal']}")
    spec = GD.CRAFTS.get((kind, key))
    if spec:
        parts = [f"мастери {game_item_name(mk, mkey)} {need}" for mk, mkey, need in spec.get("mastery", [])]
        parts += [f"мастери {game_item_name('style', mkey)} {need}" for mkey, need in spec.get("styles", {}).items()]
        if spec.get("title"):
            parts.append(f"титул {GD.TITLE_NAMES.get(spec['title'], spec['title'])}")
        if spec.get("heart"):
            parts.append(f"{spec['heart']} Сердце Левиафана")
        if spec.get("helped"):
            parts.append("помощь в заявках по списку")
        out.append("🛠 Крафт: " + (", ".join(parts) or "—"))
    return out


async def game_announce_first(uid: int, kind: str, key: str) -> None:
    """Первый участник получил предмет — объявляем в основном чате и открываем инфо получившему в личке."""
    name = esc(game_item_name(kind, key))
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
    who = mention(uid, k and k["username"], k and k["full_name"])
    src = "\n".join(esc(x) for x in item_sources(kind, key)) or "—"
    text = (f"🔓 <b>{name}</b> — первым получил(а) {who}!\n<blockquote>{src}</blockquote>\n"
            "Подробности: Мини игры → ПВП → Информация.")
    chat = await main_chat()
    if chat:
        try:
            await B().send_message(chat, R(text), disable_web_page_preview=True)
        except Exception:
            pass
    await dm(uid, text)


async def set_member_tag(user_id: int, text: str) -> None:
    """Тег участника в основном чате (пустая строка — снять)."""
    chat = await main_chat()
    if not chat:
        return
    try:
        await _tg_call("setChatMemberTag", {"chat_id": chat, "user_id": user_id, "tag": (text or "")[:16]})
    except Exception as exc:
        LOG.warning("тег не выдан %s: %s", user_id, exc)


# ---------- теги: символы ☆ (Админ) и ✧ (Глав. админ), лимит 15 ----------
TAG_MAX = 15
TAG_SUFFIX = {1: "☆", 2: "✧"}  # 1 = Админ, 2 = Глав. админ (символы, не эмодзи)
TAG_EMPTY_NAME = {1: "Админ", 2: "Глав. Админ"}


async def apply_tag(uid: int) -> None:
    """Собирает и ставит тег участника: тег пуст -> название роли; есть тег -> тег + символ роли."""
    row = await pool().fetchrow("SELECT profile_tag FROM users WHERE user_id=$1", uid)
    base = (row["profile_tag"] if row else "") or ""
    rank = await rank_of(uid)
    unique = await pool().fetchval("SELECT role FROM unique_roles WHERE user_id=$1", uid)
    if unique:  # уникальная роль: без символа, только 15 символов
        final = (base or unique)[:TAG_MAX]
    elif rank in TAG_SUFFIX:
        if base:
            suffix = TAG_SUFFIX[rank]
            final = base[:TAG_MAX - len(suffix)] + suffix
        else:
            final = TAG_EMPTY_NAME[rank]
    else:
        final = base[:TAG_MAX]
    await set_member_tag(uid, final)


async def tag_request_send(msg: Message, text: str) -> None:
    """Запрос на установку тега — в тему администрации 2.0 с кнопками."""
    chat = await admin_chat()
    user = msg.from_user
    body = (f"🏷 <b>Запрос на тег</b>\n<blockquote>Участник: {mention(user.id, user.username, user.full_name)}\n"
            f"Тег: <b>{esc(text)}</b></blockquote>")
    markup = kb([btn("Установить", f"tagok_{user.id}", icon_id="5260416304224936047", style="success"),
                 btn("Отказать", f"tagno_{user.id}", icon_id="5260342697075416641", style="danger")])
    if chat:
        await B().send_message(chat, R(body), message_thread_id=thread(TOPICS["admins2"]), reply_markup=markup)


@dp.callback_query(F.data.startswith(("tagok_", "tagno_")))
async def tag_decide(cb: CallbackQuery):
    if await rank_of(cb.from_user.id) < 1 and cb.from_user.id != CREATOR_ID:
        await cb.answer("Только администрация.", show_alert=True)
        return
    ok, uid = cb.data.startswith("tagok_"), int(cb.data.split("_", 1)[1])
    req = await get_config(f"tagreq_{uid}")
    if not req:
        await cb.answer("Запрос уже обработан.", show_alert=True)
        return
    await set_config(f"tagreq_{uid}", "")
    by = mention(cb.from_user.id, cb.from_user.username, cb.from_user.full_name)
    if ok:
        await pool().execute("UPDATE users SET profile_tag=$2 WHERE user_id=$1", uid, req)
        await apply_tag(uid)
        verdict = f"✅ Установлен: <b>{esc(req)}</b> — {by}"
        await dm(uid, f"Ваш тег одобрен: <b>{esc(req)}</b>")
    else:
        verdict = f"❌ Отказано — {by}"
        await dm(uid, f"Запрос на тег <b>{esc(req)}</b> отклонён администрацией.")
    try:
        await cb.message.edit_text(R(cb.message.html_text + f"\n\n{verdict}"), reply_markup=None)
    except Exception:
        pass
    await cb.answer("Готово")


async def set_rank(user_id: int, username: str | None, rank: int) -> None:
    level = {0: 0, 1: 1, 2: 2}[rank]
    await pool().execute(
        """INSERT INTO moderators (user_id, username, level, role) VALUES ($1,$2,$3,$4)
           ON CONFLICT (user_id) DO UPDATE SET level=$3, username=COALESCE($2, moderators.username),
           role=$4""",
        user_id, username, level, RANK_NAMES.get(rank) if rank else None)
    await apply_tag(user_id)
    if rank == 0:
        await pool().execute("UPDATE moderators SET role=NULL WHERE user_id=$1", user_id)
        await pool().execute("DELETE FROM admin_rights WHERE user_id=$1", user_id)
        await strip_admin(user_id)


async def change_rank(msg: Message, delta: int) -> None:
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return
    if not await mod_group(msg):
        return
    args = command_args(msg)
    target = await resolve_target(msg, args[0] if args else None)
    if target is None or target == "bot":
        await reply(msg, "({8})Ответьте на сообщение пользователя либо укажите @username.")
        return
    uid, uname, fname = target
    if uid == CREATOR_ID:
        await reply(msg, "({14})Ранг создателя изменить нельзя.")
        return
    import json
    new = max(0, min(2, await rank_of(uid) + delta))
    await set_rank(uid, uname, new)
    report: list[str] = []
    if new > 0:
        await pool().execute(
            """INSERT INTO admin_rights (user_id, role, rights, updated_at) VALUES ($1,$2,$3::jsonb,$4)
               ON CONFLICT (user_id) DO UPDATE SET role=$2, updated_at=$4""",
            uid, RANK_NAMES[new], json.dumps(DEFAULT_RIGHTS), now_ts())
        report = await grant_default_access(uid, uname, fname, RANK_NAMES[new], msg)
    text = f"({{20}}){mention(uid, uname, fname)} — теперь: <b>{RANK_NAMES[new]}</b>"
    if report:
        text += "\n" + "\n".join(report)
    await reply(msg, text)
    await refresh_admin_list()


@dp.message(Command("upmod"))
async def upmod_cmd(msg: Message):
    await change_rank(msg, +1)


@dp.message(Command("downmod"))
async def downmod_cmd(msg: Message):
    await change_rank(msg, -1)


# ============================== /premmod ==============================
class PremMod(StatesGroup):
    role = State()
    rights = State()


def premmod_markup(rights: dict) -> InlineKeyboardMarkup:
    rows = []
    for key, title, emoji_n, _ in PERM_RIGHTS:
        rows.append([btn(f"({{{emoji_n}}}) {title}", f"pm_t_{key}", style="success" if rights.get(key) else None)])
    rows.append([btn("Готово ({20})", "pm_done")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(Command("premmod"))
async def premmod_cmd(msg: Message, state: FSMContext):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return
    if not await mod_group(msg):
        return
    args = command_args(msg)
    target = await resolve_target(msg, args[0] if args else None)
    if target is None or target == "bot":
        await reply(msg, "({8})Ответьте на сообщение пользователя либо укажите @username.")
        return
    uid, uname, fname = target
    await state.clear()
    await state.set_state(PremMod.role)
    await state.update_data(uid=uid, uname=uname, fname=fname, rights={})
    await reply(msg, "Напишите роль для админа ({24})\n<i>Отмена: /cancel</i>")


@dp.message(PremMod.role, F.text, ~F.text.startswith("/"))
async def premmod_role(msg: Message, state: FSMContext):
    if msg.from_user.id != CREATOR_ID:
        return
    role = msg.text.strip()[:64]
    await state.update_data(role=role)
    await state.set_state(PremMod.rights)
    data = await state.get_data()
    await reply(msg, "Выберите админские права для участника:", premmod_markup(data.get("rights", {})))


@dp.callback_query(F.data.startswith("pm_t_"))
async def premmod_toggle(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    data = await state.get_data()
    if await state.get_state() != PremMod.rights.state or "uid" not in data:
        await cb.answer("Сессия устарела — повторите /premmod.", show_alert=True)
        return
    key = cb.data.removeprefix("pm_t_")
    rights = dict(data.get("rights", {}))
    rights[key] = not rights.get(key)
    await state.update_data(rights=rights)
    await cb.message.edit_reply_markup(reply_markup=premmod_markup(rights))
    await cb.answer()


async def promote_in(chat_id: int, user_id: int, rights: dict, title: str) -> bool:
    kw = {"can_manage_chat": True}
    for key, _, _, field in PERM_RIGHTS:
        kw[field] = bool(rights.get(key))
    attempts = [dict(kw)]
    no_tags = {k: v for k, v in kw.items() if k != "can_manage_tags"}
    attempts.append(no_tags)
    attempts.append({k: v for k, v in no_tags.items() if k != "can_manage_topics"})
    ok = False
    for attempt in attempts:
        try:
            await B().promote_chat_member(chat_id, user_id, **attempt)
            ok = True
            break
        except TypeError:
            continue
        except Exception as exc:
            LOG.warning("promote failed in %s: %s", chat_id, exc)
            continue
    if ok:
        try:
            await B().set_chat_administrator_custom_title(chat_id, user_id, title[:16])
        except Exception:
            pass
    return ok


async def is_member(chat_id: int, user_id: int) -> bool:
    try:
        member = await B().get_chat_member(chat_id, user_id)
        return member.status in ("member", "administrator", "creator", "restricted")
    except Exception:
        return False


DEFAULT_RIGHTS = {"delete": True, "invite": True}  # остальное можно поменять вручную в Telegram


async def grant_default_access(uid: int, uname, fname, title: str, msg: Message) -> list[str]:
    """Админка в обоих чатах с минимальными правами (удаление сообщений + пригласительные ссылки)."""
    report = []
    main_id, adm_id = await main_chat(), await admin_chat()
    for label, chat_id in (("Основной чат", main_id), ("Админ-чат", adm_id)):
        if not chat_id:
            continue
        if await is_member(chat_id, uid):
            if await is_tg_admin(chat_id, uid):
                try:
                    await B().set_chat_administrator_custom_title(chat_id, uid, title[:16])
                except Exception:
                    pass
                report.append(f"{e(20)} {label}: уже администратор, права не менял")
            else:
                ok = await promote_in(chat_id, uid, DEFAULT_RIGHTS, title)
                report.append(f"{e(20) if ok else e(14)} {label}: {'админка выдана' if ok else 'не удалось выдать админку'}")
        elif chat_id == adm_id:
            try:
                invite = await B().create_chat_invite_link(
                    chat_id, member_limit=1, expire_date=datetime.now(timezone.utc) + timedelta(days=3),
                    name=f"admin {uid}")
                if not await dm(uid, f"{e(21)} Вас назначили в администрацию HuBBlox: <b>{esc(title)}</b>\n"
                                     f"Вступите в админ-чат по одноразовой ссылке:\n{invite.invite_link}"):
                    await B().send_message(msg.chat.id, R(
                        f"{e(26)} {mention(uid, uname, fname)}, вступите в админ-чат по одноразовой ссылке:\n{invite.invite_link}"),
                        **thread_kwargs(msg))
                report.append(f"{e(26)} {label}: отправлена одноразовая ссылка")
            except Exception as exc:
                report.append(f"{e(14)} {label}: не удалось создать ссылку ({esc(exc)})")
    return report


@dp.message(Command("uniqrole"))
async def uniqrole_cmd(msg: Message):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return
    if not await mod_group(msg):
        return
    import json
    tokens = command_args(msg)
    token = tokens.pop(0) if (not real_reply(msg) and tokens and tokens[0].startswith("@")) else None
    role = " ".join(tokens).strip()
    target = await resolve_target(msg, token)
    if target is None or target == "bot" or not role:
        await reply(msg, "({8})<b>Ошибка выдачи уникальной роли</b>\n<blockquote>Ответьте на сообщение участника или укажите @username и напишите роль:\n"
                         "<i>/uniqrole &lt;роль&gt;</i>\n<i>/uniqrole @username &lt;роль&gt;</i></blockquote>")
        return
    uid, uname, fname = target
    role = role[:32]
    await pool().execute(
        """INSERT INTO unique_roles (user_id, username, role, created_at) VALUES ($1,$2,$3,$4)
           ON CONFLICT (user_id) DO UPDATE SET username=COALESCE($2, unique_roles.username), role=$3""",
        uid, uname, role, now_ts())
    await apply_tag(uid)
    await reply(msg, f"({{20}}){mention(uid, uname, fname)} — уникальная роль: <b>{esc(role)}</b>\n"
                     "Тег выдан автоматически. Роль не даёт прав админа и не добавляет в админ-чат.")
    await refresh_admin_list()


@dp.message(Command("uniqrole_del"))
async def uniqrole_del_cmd(msg: Message):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return
    if not await mod_group(msg):
        return
    args = command_args(msg)
    target = await resolve_target(msg, args[0] if args else None)
    if target is None or target == "bot":
        await reply(msg, "({8})Ответьте на сообщение участника или укажите @username.")
        return
    uid, uname, fname = target
    res = await pool().execute("DELETE FROM unique_roles WHERE user_id=$1", uid)
    if not res.endswith("1"):
        await reply(msg, "({8})У этого участника нет уникальной роли.")
        return
    if await rank_of(uid) == 0:
        await pool().execute("DELETE FROM admin_rights WHERE user_id=$1", uid)
        await strip_admin(uid)
    await reply(msg, f"({{20}})Уникальная роль у {mention(uid, uname, fname)} снята.")
    await refresh_admin_list()


@dp.callback_query(F.data == "pm_done")
async def premmod_done(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    data = await state.get_data()
    if await state.get_state() != PremMod.rights.state or "uid" not in data:
        await cb.answer("Сессия устарела — повторите /premmod.", show_alert=True)
        return
    import json
    uid, uname, role, rights = data["uid"], data.get("uname"), data.get("role", "Админ"), data.get("rights", {})
    await state.clear()
    await pool().execute(
        """INSERT INTO moderators (user_id, username, level, role) VALUES ($1,$2,1,$3)
           ON CONFLICT (user_id) DO UPDATE SET username=COALESCE($2, moderators.username), role=$3,
           level=CASE WHEN moderators.level = 0 THEN 1 ELSE moderators.level END""", uid, uname, role)
    await pool().execute(
        """INSERT INTO admin_rights (user_id, role, rights, updated_at) VALUES ($1,$2,$3::jsonb,$4)
           ON CONFLICT (user_id) DO UPDATE SET role=$2, rights=$3::jsonb, updated_at=$4""",
        uid, role, json.dumps(rights), now_ts())
    report = []
    main_id, adm_id = await main_chat(), await admin_chat()
    for label, chat_id in (("Основной чат", main_id), ("Админ-чат", adm_id)):
        if not chat_id:
            continue
        if await is_member(chat_id, uid):
            ok = await promote_in(chat_id, uid, rights, role)
            report.append(f"{e(20) if ok else e(14)} {label}: {'права выданы' if ok else 'не удалось выдать права'}")
        elif chat_id == adm_id:
            try:
                invite = await B().create_chat_invite_link(
                    chat_id, member_limit=1, expire_date=datetime.now(timezone.utc) + timedelta(days=3),
                    name=f"admin {uid}")
                text = (f"{e(21)} Вас назначили администратором HuBBlox: <b>{esc(role)}</b>\n"
                        f"Вступите в чат администрации по одноразовой ссылке:\n{invite.invite_link}")
                sent = await dm(uid, text)
                if not sent:
                    await B().send_message(cb.message.chat.id, R(
                        f"{e(26)} {mention(uid, uname, data.get('fname'))}, вступите в админ-чат по одноразовой ссылке:\n{invite.invite_link}"),
                        **thread_kwargs(cb.message))
                report.append(f"{e(26)} {label}: отправлена одноразовая ссылка")
            except Exception as exc:
                report.append(f"{e(14)} {label}: не удалось создать ссылку ({esc(exc)})")
    chosen = ", ".join(t for k, t, _, _ in PERM_RIGHTS if rights.get(k)) or "без прав"
    await edit(cb, f"{e(20)} <b>{mention(uid, uname, data.get('fname'))}</b> — <b>{esc(role)}</b>\n"
                   f"<blockquote>Права: {esc(chosen)}</blockquote>\n" + "\n".join(report))
    await refresh_admin_list()


# =================== ВХОД В ЧАТЫ: ВЕРИФИКАЦИЯ И АДМИН-ЧАТ ===================
WELCOME_RULES = (
    f"<blockquote>{e(73)}Незнание правил не освобождает от наказания. Правила — в теме «Правила».</blockquote>\n"
    f"{e(61)}<b>Коротко, как всё устроено</b>\n"
    "<blockquote>• <b>DuoSup</b> (кнопка ниже) — главное меню в личке: Сток, Заявки, Профиль, Вики, Навигация.\n"
    "• <b>Заявки</b> на рейды, морские ивенты, ивенты, трейды и триалы создаются в боте и публикуются в своих темах чата.\n"
    "• <b>Сток</b> фруктов — в теме «Стоки 24/7», уведомления о нужных фруктах — в боте.\n"
    "• <b>Профиль</b> — /profile: ник Roblox, варны, награды. Укажите ник Roblox, он нужен для заявок.\n"
    "• <b>Нарушения и апелляции</b> — в боте: «Мои нарушения».\n"
    "• <b>Вопрос администрации</b> — в боте: «Вопрос | Ответ».\n"
    "• <b>Вики</b> — /wiki название: фрукты, предметы, скиллы.</blockquote>"
)


_last_prompt: dict[int, float] = {}


async def start_verification(chat_id: int, user, on_write: bool = False, topic: int | None = None) -> None:
    """Показывает кнопку «Я не бот» (не чаще раза в 2 минуты на человека)."""
    import time
    if time.time() - _last_prompt.get(user.id, 0) < 120:
        return
    _last_prompt[user.id] = time.time()
    await pool().execute(
        "INSERT INTO captcha_pending (user_id, chat_id, joined_at) VALUES ($1,$2,$3) "
        "ON CONFLICT (user_id) DO UPDATE SET chat_id=$2, joined_at=$3", user.id, chat_id, now_ts())
    m = mention(user.id, user.username, user.full_name)
    if on_write:
        text = (f"{e(8)} {m}, подтвердите, что вы не бот.\n"
                "<blockquote>Сообщения неподтверждённых участников удаляются. Нажмите кнопку ниже.</blockquote>")
    else:
        text = (f"👋 Добро пожаловать, {m}!\nРады видеть вас в нашем сообществе.\n"
                "Пожалуйста, подтвердите свой профиль.")
    try:
        # при входе — в тему «Чат»; при сообщении в другом месте — прямо в ту тему, где человек написал
        target_topic = topic if on_write else TOPICS["chat"]
        await B().send_message(chat_id, R(text), message_thread_id=thread(target_topic),
                               reply_markup=kb([btn("({20}) Я не бот", f"verify_{user.id}")]))
    except Exception:
        LOG.exception("welcome send failed")


async def is_tg_admin(chat_id: int, user_id: int) -> bool:
    try:
        member = await B().get_chat_member(chat_id, user_id)
        return member.status in ("administrator", "creator")
    except Exception:
        return False


@dp.message(F.new_chat_members)
async def on_new_members(msg: Message):
    if msg.chat.id != await main_chat():
        return
    for user in msg.new_chat_members or []:
        if user.is_bot:
            continue
        await remember_user(user, joined=True)
        if await is_banned(user.id):
            await mute_everywhere(user.id, None)
            continue
        if await rank_of(user.id) > 0:
            continue
        row = await user_row(user.id)
        if row and row["verified"]:
            continue
        await start_verification(msg.chat.id, user)


@dp.chat_member()
async def on_chat_member(update: ChatMemberUpdated):
    if await exc_enforce(update):
        return
    old, new = update.old_chat_member.status, update.new_chat_member.status
    joined = old in ("left", "kicked") and new in ("member", "restricted")
    if not joined:
        return
    user = update.new_chat_member.user
    if user.is_bot:
        return
    await remember_user(user, joined=True)
    chat_id = update.chat.id
    if chat_id == await admin_chat():
        row = await pool().fetchrow("SELECT role, rights FROM admin_rights WHERE user_id=$1", user.id)
        if row and await rank_of(user.id) > 0:  # уникальные роли в админ-чат не добавляются
            import json
            rights = row["rights"] if isinstance(row["rights"], dict) else json.loads(row["rights"] or "{}")
            if await promote_in(chat_id, user.id, rights, row["role"] or "Админ"):
                try:
                    await B().send_message(chat_id, R(f"{e(20)} {mention(user.id, user.username, user.full_name)} "
                                                      f"вступил в админ-чат. Права выданы: <b>{esc(row['role'])}</b>"),
                                           message_thread_id=thread(TOPICS["mod_chat"]))
                except Exception:
                    pass
        return
    if chat_id != await main_chat():
        return
    if await is_banned(user.id):
        await mute_everywhere(user.id, None)
        return
    if await rank_of(user.id) > 0:
        return
    row = await user_row(user.id)
    if row and row["verified"]:
        return
    await start_verification(chat_id, user)

@dp.callback_query(F.data.startswith("verify_"))
async def verify_cb(cb: CallbackQuery):
    uid = int(cb.data.split("_")[1])
    if cb.from_user.id != uid:
        await cb.answer("Эта кнопка не для вас.", show_alert=True)
        return
    chat_id = cb.message.chat.id
    if not await is_banned(uid) and await get_warns(uid) < 2:
        try:  # снимаем только старое ограничение «до верификации»; муты за варны не трогаем
            await B().restrict_chat_member(chat_id, uid, permissions=await default_permissions(chat_id))
        except Exception:
            pass
    await pool().execute("UPDATE users SET verified=TRUE, roblox_prompt_pending=TRUE WHERE user_id=$1", uid)
    await pool().execute("DELETE FROM captcha_pending WHERE user_id=$1", uid)
    m = mention(uid, cb.from_user.username, cb.from_user.full_name)
    text = f"👋 Добро пожаловать, {m}\nСтатус профиля: {e(20)} Верифицирован\n{WELCOME_RULES}"
    try:
        await cb.message.edit_text(R(text), reply_markup=kb([btn("({44}) Открыть DuoSup", url=f"https://t.me/{BOT_USERNAME}?start=verified")]))
    except Exception:
        pass
    await cb.answer("Профиль подтверждён")
    await dm(uid, "({24})Укажите ваш ник в Roblox.")


# ============================ УДАЛЕНИЕ СООБЩЕНИЙ ============================
@dp.message(Command("del"))
async def del_cmd(msg: Message):
    if not msg.from_user or not await can_use(msg.from_user.id, "del", 2):
        await reply(msg, "({15})У вас недостаточно прав")
        return
    if not await mod_group(msg):
        return
    if not real_reply(msg):
        await reply(msg, "({8})Ответьте на сообщение, которое нужно удалить.")
        return
    try:
        await real_reply(msg).delete()
        await msg.delete()
    except Exception as exc:
        await reply(msg, f"({{14}})Не удалось удалить: {esc(exc)}")


# ============================ ЛИЧНОЕ МЕНЮ ============================
import json
import traceback

LINKS["trials"] = "https://t.me/hubblox/1762"
BACK = lambda: btn("({63}) Назад", "menu_back")  # noqa: E731
MAIN_TEXT = f"Добро пожаловать в DuoSup{e(33)}\n<blockquote>Выберите нужный раздел</blockquote>"


class RaidSt(StatesGroup):
    balance = State()
    comment = State()


class SeaSt(StatesGroup):
    name = State()
    count = State()
    details = State()


class TradeSt(StatesGroup):
    create = State()
    find = State()


class TradeEditSt(StatesGroup):
    name = State()


class TrialSt(StatesGroup):
    comment = State()


class ProfileSt(StatesGroup):
    roblox = State()
    tag = State()
    comment = State()


class AppealSt(StatesGroup):
    text = State()


class QuestionSt(StatesGroup):
    text = State()


class AnswerSt(StatesGroup):
    text = State()


class EmojiSt(StatesGroup):
    fruit = State()
    race = State()
    trade = State()
    perm = State()


class RulesSt(StatesGroup):
    text = State()


ICON_CACHE: dict[str, str | None] = {"gas": None}  # иконка кнопки «Сток» = эмодзи фрукта Gas из /addemoji


async def refresh_icon_cache() -> None:
    ICON_CACHE["gas"] = (await fruit_icons()).get("gas")


def old_main_menu() -> InlineKeyboardMarkup:
    return kb(
        [btn("({72}) Ивенты", "menu_events")],
        [btn("({74}) Сток", "menu_stock", icon_id=ICON_CACHE.get("gas"))],
        [btn("({49}) Морские ивенты", "menu_sea")],
        [btn("({69}) Создать рейд", "menu_raid")],
        [btn("({48}) Создать трейд", "menu_trade")],
        [btn("({71}) Создать триал", "menu_trial")],
        [btn("({44}) Профиль", "menu_profile")],
        [btn("({10}) Мои заявки", "menu_apps")],
        [btn("({8}) Активные нарушения", "menu_violations")],
        [btn("({10}) Подать апелляцию", "menu_appeal")],
        [btn("({60}) Вопрос | ответ", "menu_question")],
        [btn("({61}) Навигация и правила", "menu_nav")],
    )


def main_menu():
    """Главное меню теперь — кнопки под строкой ввода (reply_menu), инлайн-меню не нужно."""
    return None


def back_only() -> InlineKeyboardMarkup:
    return kb([BACK()])


async def private_only(target) -> bool:
    msg = target.message if isinstance(target, CallbackQuery) else target
    if msg.chat.type == "private":
        return True
    if isinstance(target, CallbackQuery):
        await target.answer("Откройте бота в личных сообщениях.", show_alert=True)
    else:
        await spam_notice(msg, "({8})Эта команда работает только в личных сообщениях с ботом.")
    return False


def json_payload(value) -> dict:
    if isinstance(value, str):
        return json.loads(value or "{}")
    return dict(value or {})



# ======================= МЕНЮ ПОД СТРОКОЙ ВВОДА (reply-клавиатура) =======================
# id Premium Emoji для иконок кнопок. У ✍️ id пока нет — иконка обычным эмодзи.
RM_ICONS = {
    "stock": "5451882707875276247", "notify": "5458603043203327669", "profile": "5413843793147373433",
    "create": "5397916757333654639", "wiki": "5282843764451195532", "lang": "5447410659077661506",
    "nav": "5985479497586053461", "next": "5875506366050734240", "violations": "5771695636411847302",
    "faq": "5314504236132747481", "admin": "5224736245665511429", "find": "5188217332748527444",
    "games": "5361741454685256344", "back": "5875082500023258804", "refresh": "5375338737028841420",
    "history": "5413879192267805083", "roblox": "5220186290456120696",
    "apps": "5337080053119336309", "about": "5334544901428229844", "mine": "5222444124698853913",
    "help": "5443038326535759644", "edit": "5879841310902324730", "sea": "5332637016825805678",
    "events": "5350488305362315240", "trade": "5271984412089690485", "trial": "5350725881478293775",
    "raid": "5350770579202944020",
    # меню правил (/warnrule)
    "pin": "5397782960512444700", "light": "5456140674028019486", "pencil": "5395444784611480792",
    "back2": "5877536313623711363", "warn": "5447644880824181073", "react": "5337080053119336309",
    "photo": "5210956306952758910", "voice": "5388632425314140043", "sticker": "5222444124698853913",
    "appeal": "5253742260054409879",
}
JOIN = "\u2060"  # невидимый символ: отличает «Дальше» на 2-й странице от «Дальше» на 1-й


def rb(label: str, icon: str | None = None, style: str | None = None) -> KeyboardButton:
    """Кнопка reply-меню. style: 'danger' = красная, 'success' = зелёная, None = серая."""
    kwargs: dict = {}
    if icon:
        kwargs["icon_custom_emoji_id"] = RM_ICONS[icon]
    if style:
        kwargs["style"] = style
    return KeyboardButton(text=label, **kwargs)


def reply_menu(page: int = 1) -> ReplyKeyboardMarkup:
    if page == 2:
        rows = [
            [rb("Мои нарушения", "violations"), rb("Вопрос | Ответ", "faq")],
            [rb("Правила", "edit"), rb("О наборах в админ", "admin")],
            [rb("Язык / Language", "lang"), rb("О боте", "about")],
            [rb("Назад", "back", "danger")],
        ]
    else:
        rows = [
            [rb("Сток", "stock"), rb("Мини игры", "games")],
            [rb("Заявки", "apps")],
            [rb("Профиль", "profile"), rb("Вики", "wiki")],
            [rb("Навигация", "nav"), rb("Дальше", "next", "success")],
        ]
    if WEBAPP_URL:  # «Вики» открывает приложение сразу, без сообщения
        rows = [[KeyboardButton(text=b.text, web_app=WebAppInfo(url=WEBAPP_URL), icon_custom_emoji_id=b.icon_custom_emoji_id)
                 if b.text == "Вики" else b for b in r] for r in rows]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


RM_LABELS = {  # текст кнопки (без эмодзи) -> ключ
    "Сток": "stock", "Мини игры": "games", "Заявки": "apps", "Создать заявку": "apps", "Найти заявку": "apps",
    "Профиль": "profile", "Вики": "wiki", "Навигация": "nav", "Дальше": "next1",
    "Мои нарушения": "violations", "Вопрос | Ответ": "faq", "Правила": "rules",
    "О наборах в админ": "admin", "Язык / Language": "lang", "О боте": "about", "Назад": "back",
}


async def menu_button_filter(msg: Message, raw_state: str | None = None):
    if raw_state and raw_state.startswith(("AppSt:", "WarnRuleSt:")):  # эти разделы обрабатывают кнопки сами
        return False
    if msg.chat.type != "private" or not msg.text or msg.text.startswith("/"):
        return False
    key = RM_LABELS.get(re.sub(r"^[^\w]+", "", msg.text).strip())
    return {"menu_key": key} if key else False


class MenuSt(StatesGroup):
    wiki = State()


def type_menu(prefix_cb: dict[str, str], title: str) -> tuple[str, InlineKeyboardMarkup]:
    return title, kb(
        [btn("({49}) Морские ивенты", prefix_cb["sea"])], [btn("({48}) Трейды", prefix_cb["trade"])],
        [btn("({69}) Рейды", prefix_cb["raid"])], [btn("({71}) Триалы", prefix_cb["trial"])], [BACK()])


async def violations_html(uid: int) -> tuple[str, InlineKeyboardMarkup | None]:
    warns = await pool().fetch("SELECT * FROM warn_logs WHERE user_id=$1 AND is_active ORDER BY id", uid)
    ban = None
    if await is_banned(uid):
        ban = await pool().fetchrow("SELECT * FROM ban_logs WHERE user_id=$1 ORDER BY id DESC LIMIT 1", uid)
    if not warns and not ban:
        return "({20})У вас нет активных нарушений.", None
    lines, buttons = [], []
    bot_id = B().id
    for i, w in enumerate(warns, 1):
        if w["expires_at"]:
            timer = f"Снимется: {fmt_dt(w['expires_at'])} (через {fmt_left(w['expires_at'] - now_ts())})\n"
        elif w["remaining"] is not None:
            timer = f"Таймер заморожен, осталось {fmt_left(w['remaining'])} (пойдёт после снятия следующего варна)\n"
        else:
            timer = ""
        lines.append(f"<b>Варн {esc(w['warn_number'])} — {i}/{MAX_WARNS}</b>\n"
                     f"Выдан: {fmt_dt(w['created_at'])}\n{timer}<blockquote>{esc(w['reason'])}</blockquote>")
        url = msg_url(w["chat_id"], w["message_id"])
        if url and w["moderator_id"] != bot_id:
            buttons.append([btn(f"({{26}}) Перейти к сообщению {w['warn_number']}", url=url)])
    if ban:
        lines.append(f"<b>Бан {esc(ban['ban_number'])}</b>\nВыдан: {fmt_dt(ban['created_at'])}\n"
                     f"<blockquote>{esc(ban['reason'])}</blockquote>")
        url = msg_url(ban["chat_id"], ban["message_id"])
        if url and ban["moderator_id"] != bot_id:
            buttons.append([btn(f"({{26}}) Перейти к сообщению {ban['ban_number']}", url=url)])
    if await appealable(uid):
        buttons.append([btn("({10}) Подать апелляцию", "menu_appeal")])
    return "({62})<b>Ваши нарушения</b>\n" + "\n".join(lines), (InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None)


@dp.message(menu_button_filter)
async def reply_menu_click(msg: Message, state: FSMContext, menu_key: str):
    if await open_answer_filter(msg):  # ответ на развёрнутый вопрос теста, даже если текст совпал с кнопкой
        await search_open_answer(msg)
        return
    if msg.from_user.id in _tests:
        await say(msg, "({8})Сейчас идёт тест набора — сначала завершите его.")
        return
    await state.clear()
    uid = msg.from_user.id
    if menu_key == "next1":
        await say(msg, "<blockquote>Страница 2</blockquote>", reply_menu(2))
    elif menu_key in ("back", "next2"):  # на 2-й странице «Дальше» пока замыкает круг (3-й страницы нет)
        await say(msg, "<blockquote>Страница 1</blockquote>", reply_menu(1))
    elif menu_key == "stock":
        await stock_send(msg, "normal")
    elif menu_key == "games":
        await say(msg, await games_menu_text(msg.from_user.id), games_menu_markup())
    elif menu_key in ("apps", "create", "find"):
        await state.set_state(AppSt.hub)
        await say(msg, "({77})<b>Заявки</b>\nВыберите действие.", apps_hub_kb())
    elif menu_key == "profile":
        await show_profile(msg, uid, kb([btn("Редактировать профиль ({24})", "profile_edit")], [BACK()]))
    elif menu_key == "wiki":
        idx = await wiki_index()
        if not idx["on"] and uid != CREATOR_ID:
            await say(msg, "({8})Режим вики сейчас выключен.")
            return
        await state.set_state(MenuSt.wiki)
        await say(msg, "({39})<b>Вики</b>\nНазовите предмет, аксессуар или тип — и я расскажу о нём, "
                       "или откройте приложение.\n<i>Выйти: /cancel или любая кнопка меню.</i>", wiki_app_markup())
    elif menu_key == "nav":
        await say(msg, await nav_text(), back_only())
    elif menu_key == "violations":
        text, markup = await violations_html(uid)
        await say(msg, text, markup)
    elif menu_key == "faq":
        wait = await question_wait(uid)
        if wait:
            await say(msg, f"⏳ Следующий вопрос можно задать через {-(-wait // 60)} мин.")
            return
        await state.set_state(QuestionSt.text)
        sent = await say(msg, "({60})<b>Вопрос | ответ</b>\nНапишите ваш вопрос одним сообщением.", back_only())
        await state.update_data(prompt_id=sent.message_id)
    elif menu_key == "rules":
        if await get_config("rules_mode") == "copy" and await get_config("rules_msg_id") and await main_chat():
            try:
                await B().copy_message(msg.chat.id, await main_chat(), int(await get_config("rules_msg_id")))
                return
            except Exception as exc:
                LOG.warning("rules in DM (copy): %s", exc)
        row = await pool().fetchrow("SELECT version, rule_text, is_html, blocks FROM rules ORDER BY created_at DESC LIMIT 1")
        if not row:
            await say(msg, "({8})Правила пока не опубликованы.")
            return
        if row["blocks"]:  # правила в Rich — показываем так же, как опубликованы
            try:
                await send_rich_blocks(msg.chat.id, rules_input_blocks(row["version"], json.loads(row["blocks"])))
                return
            except Exception as exc:
                LOG.warning("rules in DM (blocks): %s", exc)
        ver = row["version"]
        try:
            await send_rich(msg.chat.id, await rules_rich_html(str(ver), row["rule_text"], row["is_html"]), {})
        except Exception as exc:
            LOG.warning("rules in DM: Rich не получился (%s)", exc)
            body = row["rule_text"] if row["is_html"] else esc(row["rule_text"])
            for part in split_html(body):
                await _send_html_safe(msg.chat.id, R(part), None)
    elif menu_key == "admin":
        await search_info(msg)
    elif menu_key == "about":
        await say(msg, about_text(), about_markup())
    elif menu_key == "lang":
        await say(msg, "({8})Выбор языка появится в одном из ближайших обновлений.")


@dp.message(MenuSt.wiki, F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def menu_wiki_query(msg: Message, state: FSMContext):
    idx = await wiki_index()
    eid = idx["keys"].get(wiki_norm(msg.text))
    if not eid:
        await say(msg, f"({{8}})Не нашёл «{esc(msg.text.strip()[:60])}». {esc(wiki_suggest(msg.text, idx['keys']))}")
        return
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)
    await state.clear()
    await wiki_send(msg.chat.id, entry)


# ---------------------------- /start, /cancel ----------------------------
@dp.message(Command("start"))
async def start_cmd(msg: Message, state: FSMContext):
    if msg.chat.type != "private":
        await spam_notice(msg, "({8})Команда /start работает только в личных сообщениях бота.")
        return
    await state.clear()
    args = command_args(msg)
    payload = args[0] if args else ""
    m = re.fullmatch(r"appeal_(warn|ban)_(-\d{5})", payload)
    if m:
        await begin_appeal(msg, state, msg.from_user.id, m.group(1), "#" + m.group(2))
        return
    m = re.fullmatch(r"w_(\d{1,9})", payload)
    if m:  # ссылка из статьи вики: бот рассказывает об этом предмете в личке
        if not (await wiki_index())["on"] and msg.from_user.id != CREATOR_ID:
            await reply(msg, "({8})Режим вики сейчас выключен.")
            return
        entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", int(m.group(1)))
        if entry:
            await wiki_send(msg.chat.id, entry)
        else:
            await reply(msg, "({8})Такой статьи нет.")
        return
    await say(msg, MAIN_TEXT, reply_menu(1))
    row = await user_row(msg.from_user.id)
    if row and row["roblox_prompt_pending"] and not row["roblox_username"]:
        await say(msg, "({24})Укажите ваш ник в Roblox.")


@dp.message(Command("cancel"))
async def cancel_cmd(msg: Message, state: FSMContext):
    if await state.get_state() is None:
        await reply(msg, "({19})Сейчас нет незавершённого действия.")
        return
    await state.clear()
    await reply(msg, "({20})Действие отменено.")


@dp.callback_query(F.data == "menu_back")
async def menu_back(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.answer()


@dp.callback_query(F.data == "menu_events")
async def menu_events(cb: CallbackQuery):
    await edit(cb, "({72})<b>Ивенты</b>\nСкоро здесь появится новая функция.", back_only())


async def nav_text() -> str:
    return (
        f"({{61}})<b>Навигация</b>\n"
        "<b>Главное меню</b>\n<blockquote>"
        "<b>Сток</b> — актуальный сток Normal и Mirage, уведомления о нужных фруктах.\n"
        "<b>Мини игры</b> — гача и PvP: комбо, инвентарь, крафт, достижения, магазин за Gram, бои <code>!пвп</code> в теме «Чат».\n"
        "<b>Заявки</b> — создать заявку (морские ивенты, ивенты, трейды, рейды, триалы), найти чужую, «Мои заявки», «Помощь».\n"
        "<b>Профиль</b> — ник Roblox, комментарий, награды.\n"
        "<b>Вики</b> — назовите предмет, аксессуар или тип, и бот расскажет о нём.\n"
        "<b>Навигация</b> — этот раздел.\n<b>Дальше</b> — вторая страница меню.</blockquote>\n"
        "<b>Вторая страница</b>\n<blockquote>"
        "<b>Мои нарушения</b> — активные варны и баны с датой, переход к сообщению и апелляция.\n"
        "<b>Вопрос | Ответ</b> — вопрос администрации (не чаще раза в 15 минут), ответ придёт сюда.\n"
        "<b>Правила</b> — правила сообщества.\n"
        "<b>О наборах в админ</b> — тест для вступления в администрацию, когда набор открыт.\n"
        "<b>Язык / Language</b> — выбор языка (скоро).\n<b>О боте</b> — версия, что нового, на чём написан.\n"
        "<b>Назад</b> — на первую страницу.</blockquote>\n"
        "<b>Темы чата</b>\n"
        f"• {link('Рейды', LINKS['raids'])}\n• {link('Трейды', LINKS['trades'])}\n• {link('Морские ивенты', LINKS['sea'])}\n"
        f"• {link('Ивенты', LINKS['events'])}\n• {link('Триалы', LINKS['trials'])}\n• {link('Стоки 24/7', LINKS['stock'])}\n\n"
        "<b>Как сделать…</b>\n<blockquote>"
        "• Заявку на морской ивент: Заявки → Создать заявку → Морские ивенты → ивент → число игроков → комментарий.\n"
        "• Откликнуться на заявку: нажмите «Помочь» под ней в теме чата и подтвердите.\n"
        "• Указать ник Roblox: Профиль → Редактировать профиль.\n"
        "• Узнать, как получить предмет: Вики.\n"
        "• Подать апелляцию: вторая страница → Мои нарушения.</blockquote>")


@dp.callback_query(F.data == "menu_nav")
async def menu_nav(cb: CallbackQuery):
    await edit(cb, await nav_text(), back_only())


_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)[^>]*>")


def visible_len(text: str) -> int:
    """Длина текста без HTML-тегов (именно её считает Telegram)."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text or "")))


def split_html(text: str, limit: int = 3500) -> list[str]:
    """Режет длинный HTML на части по строкам вне открытых тегов — цитаты и форматирование не ломаются."""
    blocks, buf, stack = [], [], []
    for line in text.split("\n"):
        for m in _TAG_RE.finditer(line):
            name = m.group(2).lower()
            if m.group(1):
                if name in stack:
                    del stack[len(stack) - 1 - stack[::-1].index(name)]
            else:
                stack.append(name)
        buf.append(line)
        if not stack:
            blocks.append("\n".join(buf))
            buf = []
    if buf:
        blocks.append("\n".join(buf))
    chunks, cur = [], ""
    for block in blocks:
        cand = f"{cur}\n{block}" if cur else block
        if cur and visible_len(cand) > limit:
            chunks.append(cur)
            cur = block
        else:
            cur = cand
    if cur:
        chunks.append(cur)
    out = []
    for chunk in chunks:  # один сплошной блок длиннее лимита Telegram — режем по пробелам
        while visible_len(chunk) > 3900:
            cut = max(chunk.rfind("\n", 0, 3800), chunk.rfind(" ", 0, 3800))
            cut = cut if cut > 0 else 3800
            out.append(chunk[:cut])
            chunk = chunk[cut:].lstrip()
        out.append(chunk)
    return out or [""]


async def _send_html_safe(chat_id: int, body: str, thread_id: int | None):
    try:
        return await B().send_message(chat_id, body, message_thread_id=thread_id)
    except Exception as exc:
        if "parse" not in str(exc).lower() and "entities" not in str(exc).lower():
            raise
        plain = html.unescape(re.sub(r"<[^>]+>", "", body))  # если разметка сломалась — отправляем без неё
        return await B().send_message(chat_id, plain[:4096], message_thread_id=thread_id, parse_mode=None)


async def publish_rules_html(version: str, text: str, is_html: bool = False) -> None:
    """Правила -> тема «Правила» (длинный текст в нескольких сообщениях), оповещение -> тема «Оповещения»."""
    chat_id = await main_chat()
    if not chat_id:
        return
    shown = text if is_html else esc(text)  # is_html: уже с Premium Emoji и цитатами, как прислал создатель
    header = f"{e(61)} <b>Правила сообщества HuBBlox</b> • v{esc(version)}\n{SEP}\n"
    bodies = [R((header if i == 0 else "") + part) for i, part in enumerate(split_html(shown))]
    raw = await get_config("rules_msg_ids")
    try:
        old_ids = [int(x) for x in json.loads(raw)] if raw else []
    except ValueError:
        old_ids = []
    legacy = await get_config("rules_msg_id")
    if not old_ids and legacy:
        old_ids = [int(legacy)]
    try:
        new_ids = []
        for i, body in enumerate(bodies):
            posted = None
            if i < len(old_ids):
                try:
                    await B().edit_message_text(body, chat_id=chat_id, message_id=old_ids[i])
                    posted = old_ids[i]
                except Exception as exc:
                    if "not modified" in str(exc).lower():
                        posted = old_ids[i]
            if posted is None:
                posted = (await _send_html_safe(chat_id, body, thread(TOPICS["rules"]))).message_id
            new_ids.append(posted)
        for extra in old_ids[len(bodies):]:  # правила стали короче — лишние сообщения убираем
            try:
                await B().delete_message(chat_id, extra)
            except Exception:
                pass
        await set_config("rules_msg_ids", json.dumps(new_ids))
        await set_config("rules_msg_id", new_ids[0])
        url = msg_url(chat_id, new_ids[0])
        await B().send_message(chat_id, R(f"{e(26)} <b>Правила обновлены</b> (версия {esc(version)})\nОзнакомьтесь с изменениями."),
                               message_thread_id=thread(TOPICS["announce"]),
                               reply_markup=kb([btn("({26}) Открыть правила", url=url)]) if url else None)
    except Exception:
        LOG.exception("publish_rules failed")


async def rules_rich_html(version: str, text: str, is_html: bool) -> str:
    shown = text if is_html else esc(text)
    return f"<h2>Правила сообщества HuBBlox</h2><p><i>Версия {esc(version)}</i></p>" + wiki_rich_html(shown, {})


async def publish_rules(version: str, text: str, is_html: bool = False) -> None:
    """Правила — Rich-сообщением (Premium Emoji и цитаты сохраняются). Не получилось — обычным (запасной путь)."""
    chat_id = await main_chat()
    if not chat_id:
        return
    try:
        raw = await get_config("rules_msg_ids")
        old_ids = [int(x) for x in json.loads(raw)] if raw else []
        legacy = await get_config("rules_msg_id")
        if not old_ids and legacy:
            old_ids = [int(legacy)]
        mid = await send_rich(chat_id, await rules_rich_html(version, text, is_html), {}, thread(TOPICS["rules"]))
        for old in old_ids:
            try:
                await B().delete_message(chat_id, old)
            except Exception:
                pass
        await set_config("rules_msg_ids", json.dumps([mid] if mid else []))
        await set_config("rules_msg_id", mid or "")
        await set_config("rules_mode", "html")
        url = msg_url(chat_id, mid) if mid else None
        await B().send_message(chat_id, R(f"{e(26)} <b>Правила обновлены</b> (версия {esc(version)})\nОзнакомьтесь с изменениями."),
                               message_thread_id=thread(TOPICS["announce"]),
                               reply_markup=kb([btn("({26}) Открыть правила", url=url)]) if url else None)
        return
    except Exception as exc:
        LOG.warning("rules: Rich не получился (%s), публикую обычным сообщением", exc)
    try:
        await dm(CREATOR_ID, f"{e(8)}<b>Правила: Rich-сообщение не получилось</b>, опубликовал обычным (по частям).\nПричина — смотрите в логах Railway: строка «rules: Rich не получился».")
    except Exception:
        pass
    await set_config("rules_mode", "html")
    await publish_rules_html(version, text, is_html)


@dp.message(Command("setrules"))
async def setrules_cmd(msg: Message, state: FSMContext):
    if not await redact_zone(msg):
        return
    await state.set_state(RulesSt.text)
    await reply(msg, "({24})Отправьте правила одним сообщением — обычным или <b>Rich</b>. Rich-сообщение бот скопирует как есть (Premium Emoji, цитаты, подчёркивание) и добавит версию заголовком после первого заголовка.\n<i>Отмена: /cancel</i>")


@dp.message(RulesSt.text, F.text, ~F.text.startswith("/"))
async def setrules_text(msg: Message, state: FSMContext):
    await state.clear()
    rules_html = msg.html_text.strip()  # сохраняет Premium Emoji, цитаты, жирный/курсив и ссылки
    version = str(1 + int(await pool().fetchval("SELECT COUNT(*) FROM rules") or 0))
    await pool().execute("INSERT INTO rules (version, rule_text, created_at, is_html) VALUES ($1,$2,$3,TRUE)",
                         version, rules_html, now_ts())
    await reply(msg, f"({{20}})Правила обновлены (версия {version}).")
    await publish_rules(version, rules_html, True)


# ------------------------------- ПРОФИЛЬ -------------------------------
PROFILE_ICONS = {"tag": "5854776233950188167", "msgs": "5891243564309942507", "warn": "5881702736843511327",
                 "date": "5967412305338568701", "award": "5350488305362315240"}
PROFILE_FALLBACK = {"tag": "📌", "msgs": "💬", "warn": "⚠️", "date": "🗓", "award": "🏆", "titles": "🔴", "ach": "🔴"}
PROFILE_SEP = "━┅━┅━┅━┅━≪•≫━┅━┅━┅━┅━"
# 🔴 у «Титулы» и «Достижения» — настраиваются в /addemoji → «Эмодзи профиля»
PROFILE_CUSTOM = [("titles", "Титулы (🔴)"), ("ach", "Достижения (🔴)")]
# Режимы показа профиля Rich-блоками (если Telegram не принял — пробуем следующий):
# 0 — ник по центру (pullquote) + раскрывающиеся блоки (details); 1 — без центрирования; 2 — старые цитаты
PROFILE_MODES = (0, 1, 2)


async def profile_icons() -> dict[str, str]:
    out = dict(PROFILE_ICONS)
    for r in await pool().fetch("SELECT key, value FROM config WHERE key LIKE 'custom_emoji_profile_%' AND value <> ''"):
        out[r["key"].removeprefix("custom_emoji_profile_")] = r["value"]
    return out


async def profile_data(user_id: int) -> dict:
    row = await user_row(user_id)
    known = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", user_id)
    mod = await pool().fetchrow("SELECT role, level FROM moderators WHERE user_id=$1", user_id)
    active, titles, ach = await game_profile_data(user_id)
    return {
        "username": known["username"] if known else None, "full_name": (known and known["full_name"]) or "",
        "tag": (row and row["profile_tag"]) or active or (mod and mod["level"] > 0 and mod["role"]) or "—",
        "warns": int(row["warns"]) if row else 0, "msgs": int(row["messages_count"]) if row else 0,
        "comment": (row and row["profile_comment"]) or "—", "nick": row and row["roblox_username"],
        "comment_blocks": (json.loads(row["profile_comment_blocks"]) if row and row["profile_comment_blocks"] else None),
        "awards": [x.strip() for x in ((row and row["achievements"]) or "").split("\n") if x.strip()],
        "titles": titles, "ach": ach, "active": active, "joined": fmt_date(row["joined_at"] if row else None),
        **await profile_game(user_id),
    }


async def profile_game(uid: int) -> dict:
    """Mini-Game: Honor/Bounty и текущее комбо. Пустые слоты (нет меча и т.п.) не показываются."""
    p = await game_player(uid)
    inv = await game_inventory(uid)
    combo = await game_combo_get(uid, inv)
    icons = await trade_icons()
    items = []
    for slot in COMBO_SLOTS:
        key = combo.get(slot)
        if key:
            icon = game_icon_id(icons, slot, key, inv[slot].get(key, False)) or GI[SLOT_GI[slot]]
            items.append((icon, GI_FALLBACK[SLOT_GI[slot]], game_item_name(slot, key)))
    return {"honor": int(p["honor"] or 0), "bounty": int(p["bounty"] or 0), "combo": items}


async def profile_html(user_id: int) -> str:
    """Запасной вариант профиля обычным сообщением (если Rich-сообщения недоступны)."""
    from urllib.parse import quote
    d = await profile_data(user_id)
    ic = await profile_icons()

    def pe(k: str) -> str:
        return custom_emoji_html(ic.get(k), PROFILE_FALLBACK[k])

    who = f"@{esc(d['username'])}" if d["username"] else mention(user_id, None, d["full_name"])
    name = f" • {esc(d['full_name'])}" if d["full_name"] and d["username"] else ""
    nick = d["nick"]
    nick_line = (f"<b>{esc(nick)}</b>\n<a href=\"https://www.roblox.com/user.aspx?username={quote(nick)}\">"
                 f"↗️ Перейти в Roblox</a>") if nick else "<i>ник Roblox не указан</i>"
    titles = "\n".join(f"• {esc(t)}" + (" (надет)" if t == d["active"] else "") for t in d["titles"]) or "—"
    combo = "\n".join(f"{custom_emoji_html(i, f)} {esc(n)}" for i, f, n in d["combo"])
    return (
        f"━┅━≪{e(44)} <b>PROFILE</b>≫━┅━\n{who}{name}\n{nick_line}\n{PROFILE_SEP}\n"
        f"{pe('tag')} <b>Тег:</b> {esc(d['tag'])} <i>({len(d['tag'])}/{TAG_MAX})</i>\n{pe('warn')} <b>Варны:</b> {d['warns']}/{MAX_WARNS}\n"
        f"{pe('msgs')} <b>Кол-во сообщений:</b> {d['msgs']}\n"
        f"━┅━≪🔢<b>Mini-Game</b>≫━┅━\n"
        f"<b>Награда:</b> Honor {thousands(d['honor'])} / Bounty {thousands(d['bounty'])}\n"
        f"<b>Текущее комбо:</b>\n{combo}\n\n"
        f"<blockquote expandable><b>Комментарий</b>\n<i>{comment_html(d['comment'])}</i></blockquote>\n"
        f"<blockquote expandable><b>Награды</b> {pe('award')}\n"
        + ("\n".join(f"• {esc(x)}" for x in d["awards"]) or "—") + "</blockquote>\n"
        f"<blockquote expandable><b>Титулы</b> {pe('titles')}\n{titles}</blockquote>\n"
        f"<blockquote expandable><b>Достижения</b> {pe('ach')}\n"
        + ("\n".join(f"• {esc(x)}" for x in d["ach"]) or "—") + "</blockquote>\n"
        f"{PROFILE_SEP}\n{pe('date')} <b>В сообществе с:</b> {d['joined']}"
    )


async def profile_blocks(user_id: int, mode: int = 0) -> list:
    """Профиль Rich-блоками: ник по центру, под ним кнопка «Перейти в Roblox», блок Mini-Game,
    раскрывающиеся блоки (нажал — раскрылось)."""
    from urllib.parse import quote
    d = await profile_data(user_id)
    ic = await profile_icons()
    bold = lambda t: {"type": "bold", "text": t}  # noqa: E731

    def pe(k: str):
        return rt_icon(ic.get(k), PROFILE_FALLBACK[k])

    def fold(title: list, lines: list | None, raw_blocks: list | None = None) -> dict:
        inner = raw_blocks or [{"type": "paragraph", "text": x} for x in (lines or ["—"])]
        if mode < 2:  # настоящий раскрывающийся блок (как <details> в HTML)
            return {"type": "details", "summary": title, "blocks": inner}
        return {"type": "blockquote", "expandable": True, "blocks": [{"type": "paragraph", "text": title}, *inner]}

    who = [rt_user(user_id, d["username"], d["full_name"])]
    if d["full_name"] and d["username"]:
        who.append(f" • {d['full_name']}")
    nick = bold(d["nick"] or "—")
    blocks: list = [
        {"type": "paragraph", "text": ["━┅━≪", rt_emoji(44, "👤"), " ", bold("PROFILE"), "≫━┅━"]},
        {"type": "paragraph", "text": who},
        {"type": "pullquote", "text": nick} if mode == 0 else {"type": "paragraph", "text": nick},
    ]
    if d["nick"]:
        blocks.append({"type": "buttons", "align": "center", "buttons": [
            {"text": [{"type": "custom_emoji", "custom_emoji_id": ROBLOX_ICON, "alternative_text": "↗️"}, " Перейти в Roblox"],
             "url": f"https://www.roblox.com/user.aspx?username={quote(d['nick'])}"}]})
    blocks += [
        {"type": "paragraph", "text": PROFILE_SEP},
        {"type": "paragraph", "text": [pe("tag"), " ", bold("Тег:"), f" {d['tag']}"]},
        {"type": "paragraph", "text": [pe("warn"), " ", bold("Варны:"), f" {d['warns']}/{MAX_WARNS}"]},
        {"type": "paragraph", "text": [pe("msgs"), " ", bold("Кол-во сообщений:"), f" {d['msgs']}"]},
        {"type": "paragraph", "text": ["━┅━≪🔢", bold("Mini-Game"), "≫━┅━"]},
        {"type": "paragraph", "text": [bold("Награда:"), f" Honor {thousands(d['honor'])} / Bounty {thousands(d['bounty'])}"]},
        {"type": "paragraph", "text": bold("Текущее комбо:")},
        *[{"type": "paragraph", "text": [rt_icon(i, f), f" {n}"]} for i, f, n in d["combo"]],
        fold([bold("Комментарий")], None, d.get("comment_blocks") or [
            {"type": "paragraph", "text": [{"type": "italic", "text": comment_rich(d["comment"])}]}]),
        fold([bold("Награды"), " ", pe("award")], [f"• {a}" for a in d["awards"]]),
        fold([bold("Титулы"), " ", pe("titles")], [f"• {t}" + (" (надет)" if t == d["active"] else "") for t in d["titles"]]),
        fold([bold("Достижения"), " ", pe("ach")], [f"• {a}" for a in d["ach"]]),
        {"type": "paragraph", "text": PROFILE_SEP},
        {"type": "paragraph", "text": [pe("date"), " ", bold("В сообществе с:"), f" {d['joined']}"]},
    ]
    return blocks


async def show_profile(msg: Message, user_id: int, markup=None) -> None:
    for mode in PROFILE_MODES:  # если Telegram не принял какой-то блок — пробуем попроще
        try:
            await send_rich_blocks(msg.chat.id, await profile_blocks(user_id, mode), topic_of(msg),
                                   msg.message_id if msg.chat.type != "private" else None, markup)
            return
        except Exception as exc:
            LOG.warning("profile: Rich-блоки (режим %s) не получились: %s", mode, exc)
    await reply(msg, await profile_html(user_id), markup)


@dp.message(Command("profile"))
async def profile_cmd(msg: Message):
    if not msg.from_user:
        return
    target_id = msg.from_user.id
    rr = real_reply(msg)
    LOG.info("/profile: от=%s reply=%s (учтён=%s) тема=%s", msg.from_user.id,
             getattr(getattr(msg.reply_to_message, "from_user", None), "id", None), bool(rr),
             getattr(msg, "message_thread_id", None))
    if rr and rr.from_user:
        u = rr.from_user
        if u.is_bot:
            await reply(msg, "🤖 У ботов нет профиля участника.")
            return
        await remember_user(u)
        target_id = u.id
    owner_dm = msg.chat.type == "private" and target_id == msg.from_user.id
    markup = None
    if owner_dm:
        markup = kb([btn("Редактировать профиль ({24})", "profile_edit")], [btn("Навигация ({61})", "menu_nav")])
    await show_profile(msg, target_id, markup)


@dp.callback_query(F.data == "menu_profile")
async def menu_profile(cb: CallbackQuery):
    markup = kb([btn("Редактировать профиль ({24})", "profile_edit")], [btn("Навигация ({61})", "menu_nav")], [BACK()])
    for mode in PROFILE_MODES:
        try:
            await edit_rich_blocks(cb.message.chat.id, cb.message.message_id, await profile_blocks(cb.from_user.id, mode), markup)
            await cb.answer()
            return
        except Exception as exc:
            if "not modified" in str(exc).lower():
                await cb.answer()
                return
    await edit(cb, await profile_html(cb.from_user.id), markup)


@dp.callback_query(F.data == "profile_edit")
async def profile_edit(cb: CallbackQuery):
    await edit(cb, "({24})<b>Редактирование профиля</b>\nЧто изменить?", kb(
        [btn("Ник Roblox ({24})", "pset_roblox")], [btn("Тег ({24})", "pset_tag")],
        [btn("Комментарий ({24})", "pset_comment")], [btn("Титул ({24})", "pset_title")],
        [btn("({63}) Назад", "menu_profile")]))


@dp.callback_query(F.data.in_({"pset_roblox", "pset_tag", "pset_comment"}))
async def profile_set(cb: CallbackQuery, state: FSMContext):
    field = cb.data.removeprefix("pset_")
    prompts = {"roblox": "Укажите ваш ник в Roblox.", "tag": "Напишите тег (до 15 символов). Он уйдёт администрации на одобрение.",
               "comment": "Напишите комментарий для профиля (до 400 символов, Premium Emoji сохраняются)."}
    await state.set_state(getattr(ProfileSt, field))
    await edit(cb, f"({{24}}){prompts[field]}\n<i>Отмена: /cancel</i>")


ROBLOX_RE = re.compile(r"[A-Za-z0-9_]{3,20}")


async def save_roblox(msg: Message) -> bool:
    nick = (msg.text or "").strip()
    if not ROBLOX_RE.fullmatch(nick):
        await reply(msg, "({8})Ник должен содержать от 3 до 20 символов: латиница, цифры и «_».")
        return False
    await pool().execute("UPDATE users SET roblox_username=$2, roblox_prompt_pending=FALSE WHERE user_id=$1",
                         msg.from_user.id, nick)
    return True


@dp.message(ProfileSt.roblox, F.text, ~F.text.startswith("/"))
async def profile_roblox_msg(msg: Message, state: FSMContext):
    if await save_roblox(msg):
        await state.clear()
        await reply(msg, "({20})Ник Roblox обновлён.", main_menu())


@dp.message(ProfileSt.tag, F.text, ~F.text.startswith("/"))
async def profile_tag_msg(msg: Message, state: FSMContext):
    text = msg.text.strip()
    if not text or len(text) > TAG_MAX:
        await reply(msg, f"({{8}})Тег должен быть от 1 до {TAG_MAX} символов.")
        return
    await set_config(f"tagreq_{msg.from_user.id}", text)
    await tag_request_send(msg, text)
    await state.clear()
    await reply(msg, "({20})Запрос на тег отправлен администрации. Ответ придёт в личку.", main_menu())


PROFILE_COMMENT_MAX = 1000
_COMMENT_EMOJI = re.compile("\u27e6(\\d+)\\|([^\u27e7]*)\u27e7")


def comment_html(comment: str) -> str:
    """Комментарий профиля в HTML: маркеры ⟦id|эмодзи⟧ -> <tg-emoji>, остальное экранируется."""
    out, pos = [], 0
    for m in _COMMENT_EMOJI.finditer(comment):
        out.append(esc(comment[pos:m.start()]))
        out.append(custom_emoji_html(m.group(1), esc(m.group(2)) or "▫️"))
        pos = m.end()
    out.append(esc(comment[pos:]))
    return "".join(out)


def comment_rich(comment: str) -> list:
    """Комментарий профиля для Rich-текста: Premium Emoji остаются премиумом."""
    parts, pos = [], 0
    for m in _COMMENT_EMOJI.finditer(comment):
        if m.start() > pos:
            parts.append(comment[pos:m.start()])
        parts.append({"type": "custom_emoji", "custom_emoji_id": m.group(1), "alternative_text": m.group(2) or "▫️"})
        pos = m.end()
    if pos < len(comment):
        parts.append(comment[pos:])
    return parts or [comment]


def _has_media(obj) -> bool:
    """Есть ли в блоках фото, видео, гифки, аудио или голосовые."""
    if isinstance(obj, dict):
        return obj.get("type") in _MEDIA_BLOCKS or any(_has_media(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_media(v) for v in obj)
    return False


def _flatten_text(obj) -> str:
    """Весь текст из блоков Rich (для проверки лимита и обычного показа в профиле)."""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        return "".join(_flatten_text(x) for x in obj)
    if isinstance(obj, dict):
        if obj.get("type") == "custom_emoji":
            return obj.get("alternative_text") or "▫️"
        parts = []
        for k, v in obj.items():
            if k == "blocks" and isinstance(v, list):
                parts.append("\n".join(_flatten_text(b) for b in v))
            elif k in ("text", "summary", "items") and isinstance(v, (str, list, dict)):
                parts.append(_flatten_text(v))
        return "".join(parts)
    return ""


def _rich_inline(raw: bytes, ents: list, start: int, end: int) -> list:
    """Текст с форматированием Telegram (entities, смещения в UTF-16) -> inline-элементы Rich.
    Сохраняются: жирный, курсив, ссылки, Premium Emoji. Остальное (подчёркивание, зачёркивание, код) — текст."""
    def seg(a: int, b: int) -> str:
        return raw[a * 2:b * 2].decode("utf-16-le")

    inside = sorted((x for x in ents if x.offset >= start and x.offset + x.length <= end),
                    key=lambda x: (x.offset, -x.length))
    out, pos, i = [], start, 0
    while i < len(inside):
        ent = inside[i]
        i += 1
        if ent.offset < pos:  # вложено в предыдущий — обработано рекурсивно
            continue
        if ent.offset > pos:
            out.append(seg(pos, ent.offset))
        a, b = ent.offset, ent.offset + ent.length
        children = [x for x in inside[i:] if x.offset >= a and x.offset + x.length <= b]
        if ent.type == "custom_emoji" and ent.custom_emoji_id:
            out.append({"type": "custom_emoji", "custom_emoji_id": ent.custom_emoji_id,
                        "alternative_text": seg(a, b) or "▫️"})
        else:
            inner = _rich_inline(raw, children, a, b)
            if ent.type == "bold":
                out.append({"type": "bold", "text": inner})
            elif ent.type == "italic":
                out.append({"type": "italic", "text": inner})
            elif ent.type == "text_link" and ent.url:
                out.append({"type": "url", "text": inner, "url": ent.url})
            else:
                out.extend(inner)
        pos = b
    if pos < end:
        out.append(seg(pos, end))
    return [x for x in out if x != ""]


async def _reject_profile_comment(msg: Message, text: str) -> None:
    await reply(msg, f"({{8}}){text}")


@dp.message(ProfileSt.comment, F.func(lambda m: not (m.text or "").startswith("/")))
async def profile_comment_msg(msg: Message, state: FSMContext):
    """Комментарий профиля: текст или Rich-статья как есть (жирный, курсив, ссылки, Premium Emoji). Фото не принимаем."""
    if any(getattr(msg, k, None) for k in ("photo", "video", "animation", "document", "audio",
                                            "voice", "video_note", "sticker")):
        await _reject_profile_comment(msg, "Фото и файлы в комментарий профиля не принимаются. Отправьте текст или Rich-статью.")
        return
    rich = rich_blocks_of(msg)
    if rich is not None:  # Rich-статья
        if _has_media(rich):
            await _reject_profile_comment(msg, "Фото и файлы в комментарий профиля не принимаются. Уберите медиа из статьи.")
            return
        blocks = rich_to_input(rich)
        plain = _flatten_text(blocks).strip()
        stored = blocks
        marker = plain
    elif msg.text:  # обычный текст с форматированием
        raw = msg.text.encode("utf-16-le")
        plain = msg.text.strip()
        stored = [{"type": "paragraph", "text": _rich_inline(raw, msg.entities or [], 0, len(raw) // 2)}]
        # старый вид с маркерами Premium Emoji для обычного профиля
        out, pos = [], 0
        for ent in sorted((x for x in (msg.entities or []) if x.type == "custom_emoji" and x.custom_emoji_id),
                          key=lambda x: x.offset):
            a, b = ent.offset * 2, (ent.offset + ent.length) * 2
            out.append(raw[pos:a].decode("utf-16-le"))
            out.append(f"\u27e6{ent.custom_emoji_id}|{raw[a:b].decode('utf-16-le')}\u27e7")
            pos = b
        out.append(raw[pos:].decode("utf-16-le"))
        marker = "".join(out).strip()
    else:
        await _reject_profile_comment(msg, "Отправьте текст или Rich-статью.")
        return
    if not plain:
        await _reject_profile_comment(msg, "Комментарий пустой.")
        return
    if len(plain) > PROFILE_COMMENT_MAX:
        await _reject_profile_comment(msg, f"Слишком длинно: максимум {PROFILE_COMMENT_MAX} символов.")
        return
    await pool().execute(
        "UPDATE users SET profile_comment=$2, profile_comment_blocks=$3 WHERE user_id=$1",
        msg.from_user.id, marker, json.dumps(stored, ensure_ascii=False))
    await state.clear()
    await reply(msg, "({20})Комментарий профиля обновлён.", main_menu())


# ============================== ЗАЯВКИ ==============================
async def fruit_icons() -> dict[str, str]:
    rows = await pool().fetch("SELECT key, value FROM config WHERE key LIKE 'custom_emoji_fruit_%' AND value <> ''")
    out = dict(DEFAULT_FRUIT_EMOJI)
    out.update({r["key"].removeprefix("custom_emoji_fruit_"): r["value"] for r in rows})
    return out


async def race_icons() -> dict[str, str]:
    rows = await pool().fetch("SELECT key, value FROM config WHERE key LIKE 'custom_emoji_race_%' AND value <> ''")
    out = dict(DEFAULT_RACE_EMOJI)
    out.update({r["key"].removeprefix("custom_emoji_race_"): r["value"] for r in rows})
    return out


async def stock_icons() -> dict[str, str]:
    """Иконки для уведомлений о стоке: у Dragon — эмодзи Permanent Dragon."""
    out = await fruit_icons()
    row = await pool().fetchval("SELECT value FROM config WHERE key='custom_emoji_perm_dragon' AND value <> ''")
    out["dragon"] = row or DEFAULT_PERM_EMOJI["dragon"]
    return out


def fruit_html(icons: dict, key: str) -> str:
    return custom_emoji_html(icons.get(key), "🍎")


def app_title(app, payload: dict) -> str:
    kind = app["kind"]
    if kind == "raid":
        name = RAID_FRUITS.get(payload.get("fruit"), ("?",))[0]
        return f"Рейд — {name} ({', '.join(payload.get('skills', []))})"
    if kind == "sea":
        return f"Морской ивент — {payload.get('event_name', '')}"
    if kind == "event":
        return f"Ивент — {payload.get('event_name', '')}"
    if kind == "trial":
        return f"Триал — {payload.get('race_name', '')}"
    return "Трейд"


STATUS_LINE = {"active": "({62}) <b>Активна</b>", "taken": "({45}) <b>Помощник найден</b>",
               "closed": "({20}) <b>Завершена</b>"}


async def helpers_html(payload: dict) -> str:
    ids = payload.get("helpers", [])
    if not ids:
        return "пока никого"
    out = []
    for h in ids:
        k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", h)
        out.append(mention(h, k and k["username"], k and k["full_name"]))
    return ", ".join(out)


async def app_text(app, closed: bool = False) -> str:
    p = json_payload(app["payload"])
    known = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", app["user_id"])
    urow = await user_row(app["user_id"])
    author = mention(app["user_id"], known and known["username"], known and known["full_name"])
    roblox = esc((urow and urow["roblox_username"]) or "—")
    n = num(app["id"])
    kind = app["kind"]
    status = "closed" if closed or app["status"] == "closed" else app["status"]
    comment = p.get("comment")
    people = [f"{e(44)} <b>Автор:</b> {author}", f"{e(73)} <b>Roblox:</b> {roblox}"]
    if kind == "raid":
        icons = await fruit_icons()
        fruit = RAID_FRUITS[p["fruit"]]
        price = sum(fruit[1].get(s, 0) for s in p["skills"])
        header = f"{e(69)} <b>Рейд</b> • <b>{n}</b>"
        details = [f"{fruit_html(icons, p['fruit'])} <b>Фрукт:</b> {esc(fruit[0])}",
                   f"{e(59)} <b>Навыки:</b> {esc(' • '.join(p['skills']))}",
                   f"{e(68)} <b>Баланс:</b> {thousands(p.get('balance', 0))} • <b>Нужно:</b> {thousands(price)}"]
        if p["fruit"] in CHIP_FRUITS:
            details.append(f"{e(70)} <b>Чип:</b> {'да' if p.get('chip') else 'нет'}")
    elif kind == "sea":
        emoji_n = SEA_EVENTS.get(p.get("event"), ("", 0))[1] or 49
        header = f"{e(emoji_n)} <b>{esc(p.get('event_name'))}</b> • <b>{n}</b>"
        details = [f"{e(45)} <b>Участников:</b> {p.get('count')}"]
    elif kind == "event":
        header = f"{e(EVENTS.get(p.get('event'), ('', 72))[1])} <b>{esc(p.get('event_name'))}</b> • <b>{n}</b>"
        details = []
    elif kind == "trial":
        icons = await race_icons()
        header = f"{e(71)} <b>Триал</b> • <b>{n}</b>"
        details = [f"{custom_emoji_html(icons.get(p.get('race')), '🧬')} <b>Раса:</b> {esc(p.get('race_name'))}"]
    else:
        header = f"{e(48)} <b>Трейд</b> • <b>{n}</b>"
        return (f"{header}\n{SEP}\n{people[0]}\n{people[1]}\n{SEP}\n<blockquote>{esc(p.get('text'))}</blockquote>\n{SEP}\n"
                f"{STATUS_LINE[status]}")
    out = [header, SEP] + people + details + [SEP]
    if comment:
        out.append(f"<blockquote>{e(25)} {esc(comment)}</blockquote>")
    out.append(f"{e(45)} <b>Помощники:</b> {await helpers_html(p)}")
    out.append(STATUS_LINE[status])
    return "\n".join(out)


def help_markup(app) -> InlineKeyboardMarkup | None:
    if app["kind"] == "trade" or app["status"] == "closed":
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[sbtn("({45}) Помочь", f"apph_{app['id']}", "success")]])


async def refresh_application_post(app_id: int) -> None:
    """Перерисовывает опубликованную заявку (помощники, статус)."""
    app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
    chat_id = await main_chat()
    if not app or not chat_id or not app["chat_message_id"]:
        return
    rich_mode = json_payload(app["payload"]).get("rich")
    if rich_mode == "blocks":
        try:
            await edit_rich_blocks(chat_id, app["chat_message_id"], await app_blocks(app), help_markup(app))
        except Exception as exc:
            if "not modified" not in str(exc).lower():
                LOG.warning("refresh blocks post failed: %s", exc)
        return
    if rich_mode:
        try:
            await edit_rich(chat_id, app["chat_message_id"], await app_rich_html(app), {}, help_markup(app))
            return
        except Exception as exc:
            if "not modified" in str(exc).lower():
                return
            LOG.warning("refresh rich post failed: %s", exc)
    try:
        await B().edit_message_text(R(await app_text(app)), chat_id=chat_id, message_id=app["chat_message_id"],
                                    reply_markup=help_markup(app))
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            LOG.warning("refresh post failed: %s", exc)


TOPIC_BY_KIND = {"raid": "raids", "sea": "sea_events", "trade": "trades", "trial": "trials", "event": "events"}


async def create_application(kind: str, user_id: int, payload: dict) -> int | None:
    """Создаёт и публикует заявку. Морские ивенты и ивенты — Rich-сообщением. Возвращает id или None, если чат не привязан."""
    chat_id = await main_chat()
    if not chat_id:
        return None
    app_id = await pool().fetchval(
        "INSERT INTO applications (user_id, kind, payload, created_at) VALUES ($1,$2,$3::jsonb,$4) RETURNING id",
        user_id, kind, json.dumps(payload), now_ts())
    app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
    thread_id = thread(TOPICS[TOPIC_BY_KIND[kind]])
    if kind in RICH_APP_KINDS:
        try:
            mid = await send_rich_blocks(chat_id, await app_blocks(app), thread_id, None, help_markup(app))
            payload["rich"] = "blocks"
            await pool().execute("UPDATE applications SET chat_message_id=$2, payload=$3::jsonb WHERE id=$1",
                                 app_id, mid, json.dumps(payload))
            return app_id
        except Exception as exc:
            LOG.warning("заявка: блоки не получились (%s), пробую HTML", exc)
        if kind in ("sea", "event"):
            try:
                mid = await send_rich(chat_id, await app_rich_html(app), {}, thread_id, None, help_markup(app))
                payload["rich"] = True
                await pool().execute("UPDATE applications SET chat_message_id=$2, payload=$3::jsonb WHERE id=$1",
                                     app_id, mid, json.dumps(payload))
                return app_id
            except Exception as exc:
                LOG.warning("заявка: Rich не получился (%s), публикую обычным сообщением", exc)
    sent = await B().send_message(chat_id, R(await app_text(app)), reply_markup=help_markup(app), message_thread_id=thread_id)
    await pool().execute("UPDATE applications SET chat_message_id=$2 WHERE id=$1", app_id, sent.message_id)
    return app_id


NO_MAIN = "({8})Основной чат ещё не привязан. Обратитесь к администрации."
SKIP_COMMENT = "<blockquote>Если комментарий не нужен — отправьте <u>-</u></blockquote>"


def clean_comment(text: str) -> str | None:
    t = (text or "").strip()
    return None if t in ("-", "–", "—", "") else t[:500]


# ------------------------------- РЕЙД -------------------------------
@dp.callback_query(F.data == "menu_raid")
async def menu_raid(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    icons = await fruit_icons()
    buttons = [btn(name, f"raid_f_{key}", icon_id=icons.get(key)) for key, (name, _) in RAID_FRUITS.items()]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("({39}) Найти рейд", "raid_find")])
    rows.append([BACK()])
    await edit(cb, "({69})<b>Создание рейда</b>\nВыберите фрукт:", InlineKeyboardMarkup(inline_keyboard=rows))


def skills_markup(fruit: str, selected: list[str]) -> InlineKeyboardMarkup:
    rows = []
    for skill, price in RAID_FRUITS[fruit][1].items():
        suffix = f" • {thousands(price)}" if price else ""
        rows.append([btn(f"{skill}{suffix}", f"raid_s_{skill}", style="success" if skill in selected else None)])
    rows.append([btn("({63}) Назад", "menu_raid"), btn("Далее ({34})", "raid_next")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def skills_text(fruit: str) -> str:
    icons = await fruit_icons()
    return (f"{fruit_html(icons, fruit)}<b>Выберите навыки для пробуждения.</b>\n"
            f"<blockquote>Можно выбрать от 1 до {len(RAID_FRUITS[fruit][1])} навыков.</blockquote>")


@dp.callback_query(F.data.startswith("raid_f_"))
async def raid_fruit(cb: CallbackQuery, state: FSMContext):
    fruit = cb.data.removeprefix("raid_f_")
    if fruit not in RAID_FRUITS:
        await cb.answer("Неизвестный фрукт", show_alert=True)
        return
    await state.update_data(fruit=fruit, skills=[])
    await edit(cb, await skills_text(fruit), skills_markup(fruit, []))


@dp.callback_query(F.data.startswith("raid_s_"))
async def raid_skill(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    fruit = data.get("fruit")
    skill = cb.data.removeprefix("raid_s_")
    if not fruit or skill not in RAID_FRUITS[fruit][1]:
        await cb.answer("Начните заново: /start", show_alert=True)
        return
    chosen = list(data.get("skills", []))
    chosen = [s for s in chosen if s != skill] if skill in chosen else chosen + [skill]
    order = list(RAID_FRUITS[fruit][1])
    chosen.sort(key=order.index)
    await state.update_data(skills=chosen)
    await cb.message.edit_reply_markup(reply_markup=skills_markup(fruit, chosen))
    await cb.answer()


@dp.callback_query(F.data == "raid_next")
async def raid_next(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not data.get("fruit"):
        await cb.answer("Начните заново: /start", show_alert=True)
        return
    if not data.get("skills"):
        await cb.answer("Выберите хотя бы один навык.", show_alert=True)
        return
    await state.set_state(RaidSt.balance)
    await edit(cb, "({24}) <b>Укажите ваш баланс фрагментов.</b>\n"
                   "<blockquote>Баланс будет округлён вниз до 1000-ых.\nОтправьте только число.</blockquote>")


@dp.message(RaidSt.balance, F.text, ~F.text.startswith("/"))
async def raid_balance(msg: Message, state: FSMContext):
    raw = msg.text.strip().replace(" ", "").replace(".", "").replace(",", "")
    if not raw.isdigit():
        await reply(msg, "({8})Отправьте только число.")
        return
    balance = int(raw) // 1000 * 1000
    await state.update_data(balance=balance)
    data = await state.get_data()
    if data["fruit"] in CHIP_FRUITS:
        icons = await fruit_icons()
        text = (f"{fruit_html(icons, 'phoenix')}Феникс/{fruit_html(icons, 'dough')}Тесто\n"
                "Вы можете купить специальный чип?\n<b>Хотите купить чип?</b>")
        await reply(msg, text, kb([btn("({20}) Да", "raid_chip_1"), btn("({14}) Нет", "raid_chip_0")]))
        return
    await state.set_state(RaidSt.comment)
    await reply(msg, f"({{24}})<b>Напишите комментарий к рейду.</b>\n{SKIP_COMMENT}")


@dp.callback_query(F.data.startswith("raid_chip_"))
async def raid_chip(cb: CallbackQuery, state: FSMContext):
    if not (await state.get_data()).get("fruit"):
        await cb.answer("Начните заново: /start", show_alert=True)
        return
    await state.update_data(chip=cb.data.endswith("_1"))
    await state.set_state(RaidSt.comment)
    await edit(cb, f"({{24}})<b>Напишите комментарий к рейду.</b>\n{SKIP_COMMENT}")


@dp.message(RaidSt.comment, F.text, ~F.text.startswith("/"))
async def raid_comment(msg: Message, state: FSMContext):
    data = await state.get_data()
    payload = {"fruit": data["fruit"], "skills": data["skills"], "balance": data.get("balance", 0),
               "chip": bool(data.get("chip")), "comment": clean_comment(msg.text)}
    app_id = await create_application("raid", msg.from_user.id, payload)
    await state.clear()
    if not app_id:
        await reply(msg, NO_MAIN)
        return
    await reply(msg, f"{e(20)} Заявка на рейд опубликована в теме «{link('Рейды', LINKS['raids'])}».", main_menu())


# ---------------------------- МОРСКИЕ ИВЕНТЫ ----------------------------
@dp.callback_query(F.data == "menu_sea")
async def menu_sea(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = []
    for key, (name, emoji_n) in SEA_EVENTS.items():
        label = f"({{{emoji_n}}}) {name}" if emoji_n else f"••• {name}"
        rows.append([btn(label, f"sea_e_{key}")])
    rows.append([btn("({39}) Найти ивент", "sea_find")])
    rows.append([BACK()])
    await edit(cb, "({49})<b>Морские ивенты</b>\nНа какой ивент собираемся?", InlineKeyboardMarkup(inline_keyboard=rows))


def count_markup() -> InlineKeyboardMarkup:
    nums = [InlineKeyboardButton(text=str(i), callback_data=f"sea_n_{i}") for i in range(2, 13)]
    rows = [nums[i:i + 4] for i in range(0, len(nums), 4)]
    rows.append([btn("({63}) Назад", "menu_sea")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


COUNT_TEXT = "<blockquote><i>Выберите количество участников.</i>\nМинимум — 2, максимум — 12.</blockquote>"


@dp.callback_query(F.data.startswith("sea_e_"))
async def sea_event(cb: CallbackQuery, state: FSMContext):
    key = cb.data.removeprefix("sea_e_")
    if key not in SEA_EVENTS:
        await cb.answer("Неизвестный ивент", show_alert=True)
        return
    if key == "other":
        await state.set_state(SeaSt.name)
        await state.update_data(event="other")
        await edit(cb, "({49})Напишите название ивента.\n<i>Отмена: /cancel</i>")
        return
    name, emoji_n = SEA_EVENTS[key]
    await state.update_data(event=key, event_name=name)
    await state.set_state(SeaSt.count)
    await edit(cb, f"({{{emoji_n}}})<b>{esc(name)}</b>\n{COUNT_TEXT}", count_markup())


@dp.message(SeaSt.name, F.text, ~F.text.startswith("/"))
async def sea_name(msg: Message, state: FSMContext):
    name = msg.text.strip()[:60]
    await state.update_data(event="other", event_name=name)
    await state.set_state(SeaSt.count)
    await reply(msg, f"({{49}})<b>{esc(name)}</b>\n{COUNT_TEXT}", count_markup())


async def ask_sea_details(target, state: FSMContext, count: int):
    await state.update_data(count=count)
    await state.set_state(SeaSt.details)
    text = "({10})<b>Напишите комментарий и детали.</b>\nЕсли не нужны — отправьте <u>-</u>."
    if isinstance(target, CallbackQuery):
        await edit(target, text)
    else:
        await reply(target, text)


@dp.callback_query(F.data.startswith("sea_n_"))
async def sea_count_cb(cb: CallbackQuery, state: FSMContext):
    if not (await state.get_data()).get("event_name"):
        await cb.answer("Начните заново: /start", show_alert=True)
        return
    await ask_sea_details(cb, state, int(cb.data.removeprefix("sea_n_")))


@dp.message(SeaSt.count, F.text, ~F.text.startswith("/"))
async def sea_count_msg(msg: Message, state: FSMContext):
    if not msg.text.strip().isdigit() or not 2 <= int(msg.text) <= 12:
        await reply(msg, "({8})Количество участников — от 2 до 12.")
        return
    await ask_sea_details(msg, state, int(msg.text))


@dp.message(SeaSt.details, F.text, ~F.text.startswith("/"))
async def sea_details(msg: Message, state: FSMContext):
    data = await state.get_data()
    payload = {"event": data["event"], "event_name": data["event_name"], "count": data["count"],
               "comment": clean_comment(msg.text)}
    app_id = await create_application("sea", msg.from_user.id, payload)
    await state.clear()
    if not app_id:
        await reply(msg, NO_MAIN)
        return
    await reply(msg, f"{e(20)}Заявка опубликована в теме «{link('Морские ивенты', LINKS['sea'])}».", main_menu())


# ------------------------------- ТРИАЛ -------------------------------
@dp.callback_query(F.data == "menu_trial")
async def menu_trial(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    icons = await race_icons()
    buttons = [btn(name, f"trial_r_{key}", icon_id=icons.get(key)) for key, name in RACES]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("({39}) Найти триал", "trial_find")])
    rows.append([BACK()])
    await edit(cb, "({71})<b>Создание Триала</b>\nВыберите расу:", InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("trial_r_"))
async def trial_race(cb: CallbackQuery, state: FSMContext):
    key = cb.data.removeprefix("trial_r_")
    names = dict(RACES)
    if key not in names:
        await cb.answer("Неизвестная раса", show_alert=True)
        return
    await state.update_data(race=key, race_name=names[key])
    await state.set_state(TrialSt.comment)
    await edit(cb, f"({{24}})<b>Напишите комментарий к триалу.</b>\n{SKIP_COMMENT}")


@dp.message(TrialSt.comment, F.text, ~F.text.startswith("/"))
async def trial_comment(msg: Message, state: FSMContext):
    data = await state.get_data()
    payload = {"race": data["race"], "race_name": data["race_name"], "comment": clean_comment(msg.text)}
    app_id = await create_application("trial", msg.from_user.id, payload)
    await state.clear()
    if not app_id:
        await reply(msg, NO_MAIN)
        return
    await reply(msg, f"{e(20)} Заявка на триал опубликована в теме «{link('Триалы', LINKS['trials'])}».", main_menu())


# ------------------------------- ТРЕЙДЫ -------------------------------
@dp.callback_query(F.data == "menu_trade")
async def menu_trade(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit(cb, "({48})<b>Трейды</b>\nВыберите действие:", kb(
        [btn("({48}) Создать трейд", "trade_create")], [btn("({39}) Найти трейд", "trade_find")],
        [btn("({62}) Активные трейды", "trade_active")], [BACK()]))


# ---- каталог предметов трейда ----
TRADE_MAX_ITEMS = 4
TRADE_COOLDOWN = 5 * 60  # один трейд раз в 5 минут
TRADE_DAILY_LIMIT = 5  # трейдов в сутки на одного участника
TRADE_MAX_RATIO = 10  # «хочу взамен» не дороже «отдаю» в 10 раз (по ценам фруктов)
TRADE_CAT_ICONS = {"gp": "5393605679615351026", "fr": "5393407496939409907",
                   "sk": "5275989434733470077", "ot": "5875271289605722323"}
TRADE_FR_ICONS = {"fn": "5393407496939409907", "fp": "5391243821264707358"}
TRADE_CAT_TITLES = {"gp": "Gamepass", "fr": "Fruit", "sk": "Skins", "ot": "Прочее"}
TRADE_SEED_GAMEPASSES = ["Dark Blade", "2x Mastery", "2x Money", "Fast Boats", "Fruit Notifier", "2x Boss Drops"]


def trade_default_catalog() -> dict:
    return {"seq": 111, "gp": [{"id": f"g{i}", "name": n} for i, n in enumerate(TRADE_SEED_GAMEPASSES, 1)]
                      + [{"id": "g102", "name": "Mythical Scrolls"}, {"id": "g103", "name": "Legendary Scrolls"},
                         {"id": "g104", "name": "+1 Fruit Storage"}],
            "sk": [],
            "ot": [{"id": "o105", "name": "Permanent Dragon Token"}, {"id": "o106", "name": "Dragon Token"},
                   {"id": "o107", "name": "Rabid Dog Blade"}, {"id": "o108", "name": "Dog Blade"}],
            "fr": []}


async def trade_catalog() -> dict:
    raw = await get_config("trade_catalog")
    if raw:
        try:
            data = json.loads(raw)
            base = trade_default_catalog()
            base.update({k: data[k] for k in ("seq", "gp", "sk", "ot", "fr") if k in data})
            return base
        except Exception:
            LOG.warning("trade_catalog повреждён, использую стандартный")
    return trade_default_catalog()


async def trade_catalog_save(cat: dict) -> None:
    await set_config("trade_catalog", json.dumps(cat, ensure_ascii=False))


async def trade_icons() -> dict[str, str]:
    """Иконки кнопок предметов: базовые фрукты (/addemoji → фрукты) + свои предметы (/addemoji → трейды)."""
    rows = await pool().fetch("SELECT key, value FROM config WHERE key LIKE 'custom_emoji_trade_%' AND value <> ''")
    perm = await pool().fetch("SELECT key, value FROM config WHERE key LIKE 'custom_emoji_perm_%' AND value <> ''")
    out = await fruit_icons()
    out.update(DEFAULT_TRADE_EMOJI)
    out.update({"perm_" + k: v for k, v in DEFAULT_PERM_EMOJI.items()})
    out.update({r["key"].removeprefix("custom_emoji_trade_"): r["value"] for r in rows})
    out.update({"perm_" + r["key"].removeprefix("custom_emoji_perm_"): r["value"] for r in perm})
    return out


def trade_icon(icons: dict, cat: str, item_id: str) -> str | None:
    """Permanent-фрукт: своё эмодзи, а если не задано — эмодзи обычного фрукта."""
    if cat == "fp":
        return icons.get("perm_" + item_id) or icons.get(item_id)
    return icons.get(item_id)


def trade_cat_list(catalog: dict, cat: str) -> list[tuple[str, str]]:
    """cat: gp / sk / ot / fn / fp. fn и fp — общие фрукты, но у fn два Dragon (West/East), у fp один Dragon."""
    if cat in ("fn", "fp"):
        # обычные: Dragon West + Dragon East; Permanent: один Dragon (включает оба). Остальное общее.
        base = TRADE_PHYS_FRUITS if cat == "fn" else FRUITS
        # старые ручные «Dragon …» из каталога скрываем: теперь они вшиты в код
        extra = [(x["id"], x["name"]) for x in catalog["fr"]
                 if x["name"].strip().lower() not in TRADE_HIDDEN_CATALOG]
        return list(base) + extra
    if cat == "sk":  # скины фруктов вшиты в код; добавленные вручную в /redacttrade — после них
        have = {n.lower() for _, n in TRADE_SKINS}
        return list(TRADE_SKINS) + [(x["id"], x["name"]) for x in catalog["sk"] if x["name"].lower() not in have]
    return [(x["id"], x["name"]) for x in catalog[cat]]


def trade_item_name(catalog: dict, cat: str, item_id: str) -> str | None:
    for k, n in trade_cat_list(catalog, cat):
        if k == item_id:
            return n
    return None


def trade_label(cat: str, name: str) -> str:
    return f"{name} (Permanent)" if cat == "fp" else name


def trade_cooldown_left(last_ts) -> int:
    return max(0, int(last_ts) + TRADE_COOLDOWN - now_ts()) if last_ts else 0


def fmt_cd(seconds: int) -> str:
    m, sec = divmod(max(0, int(seconds)), 60)
    return f"{m} мин {sec} сек" if m else f"{sec} сек"


async def trade_user_cooldown(user_id: int) -> int:
    last = await pool().fetchval("SELECT MAX(created_at) FROM applications WHERE user_id=$1 AND kind='trade'", user_id)
    return trade_cooldown_left(last)


def trade_main_kb(prefix: str, extra_rows: list | None = None) -> InlineKeyboardMarkup:
    """Главное меню трейда. prefix: trc (создание) или tre (редактор /redacttrade)."""
    rows = [[btn("Gamepass", f"{prefix}_gp", icon_id=TRADE_CAT_ICONS["gp"]),
             btn("Fruit", f"{prefix}_fr", icon_id=TRADE_CAT_ICONS["fr"])],
            [btn("Skins", f"{prefix}_sk", icon_id=TRADE_CAT_ICONS["sk"]),
             btn("Прочее", f"{prefix}_ot", icon_id=TRADE_CAT_ICONS["ot"])]]
    return InlineKeyboardMarkup(inline_keyboard=rows + (extra_rows or []))


def trade_fruit_kb(prefix: str, back_cb: str) -> InlineKeyboardMarkup:
    return kb([btn("Обычные", f"{prefix}_fn", icon_id=TRADE_FR_ICONS["fn"]),
               btn("Permanent", f"{prefix}_fp", icon_id=TRADE_FR_ICONS["fp"])], [btn("Назад", back_cb)])


def trade_selected_html(sel: list[str], catalog: dict, icons: dict) -> str:
    lines = []
    for ref, n in Counter(sel).items():  # одинаковые предметы показываем один раз с ×N
        cat, item_id = ref.split(":", 1)
        name = trade_item_name(catalog, cat, item_id)
        if name:
            mult = f" ×{n}" if n > 1 else ""
            lines.append(f"{custom_emoji_html(trade_icon(icons, cat, item_id), '▫️')} {esc(trade_label(cat, name))}{mult}")
    return "\n".join(lines)


STAGE_TITLE = {"give": "Что вы отдаёте", "want": "Что хотите взамен"}


async def trade_main_text(data: dict) -> str:
    stage = data.get("tr_stage", "give")
    give, want = list(data.get("tr_give", [])), list(data.get("tr_want", []))
    sel = give if stage == "give" else want
    text = (f"({{48}})<b>Создание трейда • шаг {1 if stage == 'give' else 2}/2</b>\n<b>{STAGE_TITLE[stage]}</b>\n"
            f"Выберите категорию. Можно до {TRADE_MAX_ITEMS} предметов (<b>{len(sel)}/{TRADE_MAX_ITEMS}</b>).")
    if give or want:
        catalog, icons = await trade_catalog(), await trade_icons()
        if give:
            text += f"\n{SEP}\n<b>Отдаю:</b>\n{trade_selected_html(give, catalog, icons)}"
        if want:
            text += f"\n{SEP}\n<b>Хочу взамен:</b>\n{trade_selected_html(want, catalog, icons)}"
    return text


def trade_main_markup(data: dict) -> InlineKeyboardMarkup:
    stage = data.get("tr_stage", "give")
    sel = data.get("tr_give" if stage == "give" else "tr_want", [])
    extra = []
    if sel and stage == "give":
        extra.append([btn("Далее ({34})", "trnext", style="success")])
    if sel and stage == "want":
        extra.append([btn("({20}) Опубликовать", "trdone", style="success")])
    extra.append([btn("Назад", "menu_trade" if stage == "give" else "trprev")])
    return trade_main_kb("trc", extra)


def trade_items_markup(cat: str, catalog: dict, icons: dict, sel: list[str]) -> InlineKeyboardMarkup:
    buttons = []
    for item_id, name in trade_cat_list(catalog, cat):
        n = sel.count(f"{cat}:{item_id}")
        buttons.append(btn(f"{name} ×{n}" if n > 1 else name, f"tri_{cat}_{item_id}",
                           icon_id=trade_icon(icons, cat, item_id), style="success" if n else None))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("Назад", "trc_fr" if cat in ("fn", "fp") else "trm")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def trade_items_text(cat: str, sel: list[str], empty: bool, stage: str = "give") -> str:
    title = {"gp": "Gamepass", "sk": "Skins", "ot": "Прочее", "fn": "Fruit • Обычные", "fp": "Fruit • Permanent"}[cat]
    text = (f"<b>{title}</b> • {STAGE_TITLE[stage].lower()}\nВыбрано: <b>{len(sel)}/{TRADE_MAX_ITEMS}</b>. "
            "Нажмите на предмет, чтобы выбрать. Нажмите ещё раз — добавится ещё один такой же (×2, ×3…), "
            "а когда места не останется, предмет уберётся.")
    if empty:
        text += "\n<blockquote>Здесь пока пусто. Администрация добавит предметы позже.</blockquote>"
    return text


@dp.callback_query(F.data == "trade_create")
async def trade_create(cb: CallbackQuery, state: FSMContext):
    left = await trade_user_cooldown(cb.from_user.id)
    if left:
        await cb.answer(f"Следующий трейд можно создать через {fmt_cd(left)}.", show_alert=True)
        return
    await state.set_state(TradeSt.create)
    data = {"tr_stage": "give", "tr_give": [], "tr_want": []}
    await state.update_data(**data)
    await edit(cb, await trade_main_text(data), trade_main_markup(data))


@dp.message(TradeSt.create, F.text, ~F.text.startswith("/"))
async def trade_create_msg(msg: Message, state: FSMContext):
    await reply(msg, "({14})Писать трейд текстом нельзя. Выбирайте предметы кнопками под сообщением выше.")


async def trade_ctx(cb: CallbackQuery, state: FSMContext) -> dict | None:
    if await state.get_state() != TradeSt.create.state:
        await cb.answer("Начните заново: Создать трейд.", show_alert=True)
        return None
    data = await state.get_data()
    return {"tr_stage": data.get("tr_stage", "give"), "tr_give": list(data.get("tr_give", [])),
            "tr_want": list(data.get("tr_want", []))}


def trade_sel_of(data: dict) -> list[str]:
    return data["tr_give" if data["tr_stage"] == "give" else "tr_want"]


@dp.callback_query(F.data == "trm")
async def trade_back_main(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    await edit(cb, await trade_main_text(data), trade_main_markup(data))


@dp.callback_query(F.data == "trnext")
async def trade_next(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    if not data["tr_give"]:
        await cb.answer("Выберите хотя бы один предмет, который отдаёте.", show_alert=True)
        return
    data["tr_stage"] = "want"
    await state.update_data(tr_stage="want")
    await edit(cb, await trade_main_text(data), trade_main_markup(data))


@dp.callback_query(F.data == "trprev")
async def trade_prev(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    data["tr_stage"] = "give"
    await state.update_data(tr_stage="give")
    await edit(cb, await trade_main_text(data), trade_main_markup(data))


@dp.callback_query(F.data == "trc_fr")
async def trade_fruit_menu(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    await edit(cb, f"({{48}})<b>Fruit</b> • {STAGE_TITLE[data['tr_stage']].lower()}\nВыберите тип фрукта. "
                   f"Выбрано: <b>{len(trade_sel_of(data))}/{TRADE_MAX_ITEMS}</b>.", trade_fruit_kb("trc", "trm"))


@dp.callback_query(F.data.regexp(r"^trc_(gp|sk|ot|fn|fp)$"))
async def trade_open_cat(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    cat = cb.data.removeprefix("trc_")
    sel = trade_sel_of(data)
    catalog = await trade_catalog()
    await edit(cb, trade_items_text(cat, sel, not trade_cat_list(catalog, cat), data["tr_stage"]),
               trade_items_markup(cat, catalog, await trade_icons(), sel))


@dp.callback_query(F.data.startswith("tri_"))
async def trade_toggle(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    sel = trade_sel_of(data)
    _, cat, item_id = cb.data.split("_", 2)
    catalog = await trade_catalog()
    if cat not in ("gp", "sk", "ot", "fn", "fp") or trade_item_name(catalog, cat, item_id) is None:
        await cb.answer("Такого предмета больше нет.", show_alert=True)
        return
    ref = f"{cat}:{item_id}"
    if sel.count(ref) and len(sel) >= TRADE_MAX_ITEMS:
        sel[:] = [x for x in sel if x != ref]  # мест нет — убираем все копии предмета
    elif len(sel) >= TRADE_MAX_ITEMS:
        await cb.answer(f"Максимум {TRADE_MAX_ITEMS} предмета в этом списке.", show_alert=True)
        return
    else:
        sel.append(ref)  # первый клик — выбрать, следующие — добавить ещё один такой же
    await state.update_data(**{"tr_give" if data["tr_stage"] == "give" else "tr_want": sel})
    await edit(cb, trade_items_text(cat, sel, False, data["tr_stage"]),
               trade_items_markup(cat, catalog, await trade_icons(), sel))


def trade_ratio_ok(give: list[dict], want: list[dict]) -> tuple[bool, str]:
    """Защита от спама: за обычные фрукты «хочу взамен» не дороже «отдаю» в TRADE_MAX_RATIO раз.
    Проверяем только если у всех предметов обеих сторон есть цена (фрукты); скины и геймпассы без цены пропускаем."""
    def total(items: list[dict]) -> int | None:
        vals = [PRICES.get(i["id"]) for i in items if i["c"] in ("fn", "fp")]
        if len(vals) != len(items) or any(v is None for v in vals):
            return None
        return sum(vals)
    g, w = total(give), total(want)
    if g is None or w is None:
        return True, ""
    if w > g * TRADE_MAX_RATIO:
        return False, "Слишком неравный обмен: «хочу взамен» дороже «отдаю» больше чем в 10 раз."
    return True, ""


def trade_items_payload(refs: list[str], catalog: dict) -> list[dict]:
    items = []
    for ref in refs:
        cat, item_id = ref.split(":", 1)
        name = trade_item_name(catalog, cat, item_id)
        if name:
            items.append({"c": cat, "id": item_id, "n": name})
    return items


SEASON_CHOICES = ["Зима", "Весна", "Лето", "Осень"]


async def seasont_text() -> str:
    cur = await get_config("trade_season") or ""
    shown = cur if cur in SEASON_CHOICES else "авто (по текущему месяцу)"
    return (f"({{48}})<b>Сезонный фон трейдов</b>\nСейчас: <b>{shown}</b>\n"
            "Выберите фон. «Авто» возвращает выбор по месяцу.")


def seasont_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn(SEASON_CHOICES[0], "tsn_Зима"), btn(SEASON_CHOICES[1], "tsn_Весна")],
        [btn(SEASON_CHOICES[2], "tsn_Лето"), btn(SEASON_CHOICES[3], "tsn_Осень")],
        [btn("Авто", "tsn_auto")],
        [btn("Закрыть", "tsn_close")],
    ])


@dp.message(Command("seasont"))
async def seasont_cmd(msg: Message, state: FSMContext):
    if not await redact_zone(msg):
        return
    await state.clear()
    await say(msg, await seasont_text(), seasont_markup())


@dp.callback_query(F.data.startswith("tsn_"))
async def seasont_set(cb: CallbackQuery):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    val = cb.data.removeprefix("tsn_")
    if val == "close":
        await cb.message.delete()
        return
    if val == "auto":
        await set_config("trade_season", "")
    elif val in SEASON_CHOICES:
        await set_config("trade_season", val)
    else:
        await cb.answer()
        return
    await edit(cb, await seasont_text(), seasont_markup())


async def trade_photo_upload(give: list, want: list) -> tuple[str, int] | None:
    """Собирает картинку и загружает в тему трейдов: возвращает (file_id, message_id) для Rich-блока."""
    try:
        from aiogram.types import BufferedInputFile
        from trade_image import compose_trade_image
        season = await get_config("trade_season") or None
        def _img_items(items: list) -> list:
            # Dragon West/East: генератор ищет файл «Dragon» + вариант (West/East) + B (обычный), запасной — DragonB
            return [{**i, "id": "dragon", "n": "Dragon", "v": "West" if i["id"] == "dragon_west" else "East"}
                    if i.get("id") in DRAGON_PHYS_IDS else i for i in items]
        data = await asyncio.to_thread(compose_trade_image, _img_items(give), _img_items(want), None, season)
        chat_id = await main_chat()
        msg = await B().send_photo(chat_id, BufferedInputFile(data, filename="trade.png"),
                                   message_thread_id=thread(TOPICS[TOPIC_BY_KIND["trade"]]))
        return msg.photo[-1].file_id, msg.message_id
    except Exception as exc:
        LOG.warning("трейд: картинка не собралась (%s)", exc)
        return None


@dp.callback_query(F.data == "trdone")
async def trade_publish(cb: CallbackQuery, state: FSMContext):
    data = await trade_ctx(cb, state)
    if data is None:
        return
    if not data["tr_give"] or not data["tr_want"]:
        await cb.answer("Выберите, что отдаёте и что хотите взамен.", show_alert=True)
        return
    async with lock_for("trade_create", cb.from_user.id):
        left = await trade_user_cooldown(cb.from_user.id)
        if left:
            await cb.answer(f"Следующий трейд можно создать через {fmt_cd(left)}.", show_alert=True)
            return
        catalog = await trade_catalog()
        give, want = trade_items_payload(data["tr_give"], catalog), trade_items_payload(data["tr_want"], catalog)
        day_count = await pool().fetchval(
            "SELECT COUNT(*) FROM applications WHERE user_id=$1 AND kind='trade' AND created_at>=$2",
            cb.from_user.id, now_ts() - 24 * 3600)
        if day_count >= TRADE_DAILY_LIMIT:
            await cb.answer(f"За сутки можно создать не больше {TRADE_DAILY_LIMIT} трейдов.", show_alert=True)
            return
        ok, why = trade_ratio_ok(give, want)
        if not ok:
            await cb.answer(why, show_alert=True)
            return
        if not give or not want:
            await cb.answer("Выбранные предметы больше недоступны.", show_alert=True)
            return
        g_text = ", ".join(trade_label(i["c"], i["n"]) for i in give)
        w_text = ", ".join(trade_label(i["c"], i["n"]) for i in want)
        ru = " ".join(RAID_FRUITS[i["id"]][0] for i in give + want if i["c"] in ("fn", "fp") and i["id"] in RAID_FRUITS)
        payload = {"give": give, "want": want, "text": f"{g_text} → {w_text}", "search": f"{g_text} {w_text} {ru}"}
        upload = await trade_photo_upload(give, want)
        if upload:
            payload["photo"] = upload[0]
        app_id = await create_application("trade", cb.from_user.id, payload)
        if upload:
            try:
                await B().delete_message(await main_chat(), upload[1])
            except Exception as exc:
                LOG.warning("трейд: служебное фото не удалено (%s)", exc)
    await state.clear()
    if not app_id:
        await edit(cb, NO_MAIN, back_only())
        return
    await edit(cb, f"{e(20)}Трейд опубликован в теме «{link('Трейды', LINKS['trades'])}».\n"
                   f"Следующий можно создать через 5 минут.", back_only())


FIND_TEXT = ("({39})<b>Поиск трейда</b>\nВыберите категорию и предмет, который ищете. "
             "Бот покажет трейды, где этот предмет <b>отдают</b>.")


@dp.callback_query(F.data == "trade_find")
async def trade_find(cb: CallbackQuery, state: FSMContext):
    await state.set_state(TradeSt.find)
    await edit(cb, FIND_TEXT, trade_main_kb("trf", [[btn("Назад", "menu_trade")]]))


@dp.message(TradeSt.find, F.text, ~F.text.startswith("/"))
async def trade_find_msg(msg: Message, state: FSMContext):
    await reply(msg, "({14})Искать текстом нельзя. Выберите предмет кнопками под сообщением выше.")


async def trade_find_ok(cb: CallbackQuery, state: FSMContext) -> bool:
    if await state.get_state() != TradeSt.find.state:
        await cb.answer("Начните заново: Найти трейд.", show_alert=True)
        return False
    return True


@dp.callback_query(F.data == "tfm")
async def trade_find_main(cb: CallbackQuery, state: FSMContext):
    if await trade_find_ok(cb, state):
        await edit(cb, FIND_TEXT, trade_main_kb("trf", [[btn("Назад", "menu_trade")]]))


@dp.callback_query(F.data == "trf_fr")
async def trade_find_fruit(cb: CallbackQuery, state: FSMContext):
    if await trade_find_ok(cb, state):
        await edit(cb, "({39})<b>Поиск • Fruit</b>\nВыберите тип фрукта:", trade_fruit_kb("trf", "tfm"))


def trade_find_markup(cat: str, catalog: dict, icons: dict) -> InlineKeyboardMarkup:
    buttons = [btn(name, f"tfi_{cat}_{item_id}", icon_id=trade_icon(icons, cat, item_id))
               for item_id, name in trade_cat_list(catalog, cat)]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("Назад", "trf_fr" if cat in ("fn", "fp") else "tfm")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.regexp(r"^trf_(gp|sk|ot|fn|fp)$"))
async def trade_find_cat(cb: CallbackQuery, state: FSMContext):
    if not await trade_find_ok(cb, state):
        return
    cat = cb.data.removeprefix("trf_")
    catalog = await trade_catalog()
    title = {"gp": "Gamepass", "sk": "Skins", "ot": "Прочее", "fn": "Fruit • Обычные", "fp": "Fruit • Permanent"}[cat]
    text = f"({{39}})<b>Поиск • {title}</b>\nВыберите один предмет."
    if not trade_cat_list(catalog, cat):
        text += "\n<blockquote>Здесь пока пусто. Администрация добавит предметы позже.</blockquote>"
    await edit(cb, text, trade_find_markup(cat, catalog, await trade_icons()))


async def trade_card(row) -> tuple[str, InlineKeyboardMarkup | None]:
    p = json_payload(row["payload"])
    known = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", row["user_id"])
    text = (f"{e(48)} <b>Трейд {num(row['id'])}</b>\n{e(44)} Автор: "
            f"{mention(row['user_id'], known and known['username'], known and known['full_name'])}")
    if "give" in p:
        catalog, icons = await trade_catalog(), await trade_icons()

        def lines(items: list) -> str:
            groups = Counter((i["c"], i["id"], i["n"]) for i in items)
            return "\n".join(f"{custom_emoji_html(trade_icon(icons, c, iid), '▫️')} {esc(trade_label(c, n))}"
                             f"{f' ×{k}' if k > 1 else ''}" for (c, iid, n), k in groups.items())
        text += f"\n<b>Отдаёт:</b>\n{lines(p['give'])}\n<b>Хочет взамен:</b>\n{lines(p.get('want', []))}"
    else:
        text += f"\n{esc(p.get('text'))}"
    url = msg_url(int(await get_config('hublox_id') or 0), row["chat_message_id"])
    return text, kb([btn("({26}) Перейти к сообщению", url=url)]) if url else None


@dp.callback_query(F.data.startswith("tfi_"))
async def trade_find_pick(cb: CallbackQuery, state: FSMContext):
    if not await trade_find_ok(cb, state):
        return
    _, cat, item_id = cb.data.split("_", 2)
    catalog = await trade_catalog()
    name = trade_item_name(catalog, cat, item_id) if cat in ("gp", "sk", "ot", "fn", "fp") else None
    if name is None:
        await cb.answer("Такого предмета больше нет.", show_alert=True)
        return
    needle = json.dumps([{"c": cat, "id": item_id}])
    # ищем только среди того, что отдают («give»); старые трейды хранили один список «items»
    rows = await pool().fetch(
        "SELECT * FROM applications WHERE kind='trade' AND status<>'closed' "
        "AND (payload->'give' @> $1::jsonb OR (NOT payload ? 'give' AND payload->'items' @> $1::jsonb)) "
        "ORDER BY id DESC LIMIT 5", needle)
    icons = await trade_icons()
    label = f"{custom_emoji_html(trade_icon(icons, cat, item_id), '▫️')} {esc(trade_label(cat, name))}"
    back = kb([btn("Назад", "trf_fr" if cat in ("fn", "fp") else "tfm")])
    await edit(cb, f"({{39}}) <b>Найдено трейдов:</b> {len(rows)}\nОтдают: {label}", back)
    for row in rows:
        text, markup = await trade_card(row)
        await say(cb, text, markup)


@dp.callback_query(F.data == "trade_active")
async def trade_active(cb: CallbackQuery):
    rows = await pool().fetch(
        "SELECT * FROM applications WHERE kind='trade' AND status<>'closed' ORDER BY id DESC LIMIT 5")
    if not rows:
        await edit(cb, "({62})<b>Активные трейды</b>\nСейчас нет активных трейдов.", kb([btn("({63}) Назад", "menu_trade")]))
        return
    await edit(cb, f"({{62}})<b>Активные трейды:</b> {len(rows)}", kb([btn("({63}) Назад", "menu_trade")]))
    for row in rows:
        text, markup = await trade_card(row)
        await say(cb, text, markup)


# ============================ /redacttrade — каталог трейдов ============================
def trade_redact_title(cat: str) -> str:
    return {"gp": "Gamepass", "sk": "Skins", "ot": "Прочее", "fr": "Fruit", "fn": "Fruit", "fp": "Fruit"}[cat]


async def trade_redact_list(cat: str):
    """Список предметов категории в редакторе: нажатие = удалить, плюс кнопка добавления."""
    catalog = await trade_catalog()
    icons = await trade_icons()
    base = "fn" if cat in ("fn", "fp") else cat
    storage = "fr" if base == "fn" else base
    buttons = []
    for item_id, name in trade_cat_list(catalog, cat):
        buttons.append(btn(name, f"tre_i_{storage}_{item_id}", icon_id=trade_icon(icons, cat, item_id)))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("({20}) Добавить", f"tre_add_{storage}", style="success")])
    rows.append([btn("Назад", "tre_fr" if storage == "fr" else "tre_m")])
    note = ("\nНовый фрукт появится и в «Обычных», и в «Permanent». Базовые фрукты (и Dragon West/East) удалить нельзя."
            if storage == "fr" else "")
    return (f"({{24}})<b>Редактор трейдов • {trade_redact_title(cat)}</b>\n"
            f"Нажмите на предмет, чтобы удалить его, или «Добавить».{note}"), InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(Command("redacttrade"))
async def redacttrade_cmd(msg: Message, state: FSMContext):
    if not await redact_zone(msg):
        return
    await state.clear()
    await say(msg, "({24})<b>Редактор трейдов</b>\nВыберите категорию:",
              trade_main_kb("tre", [[btn("Закрыть", "tre_close")]]))


def _creator_only(cb: CallbackQuery) -> bool:
    return cb.from_user.id == CREATOR_ID


@dp.callback_query(F.data == "tre_close")
async def tre_close(cb: CallbackQuery, state: FSMContext):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await state.clear()
    await cb.message.delete()


@dp.callback_query(F.data == "tre_m")
async def tre_main(cb: CallbackQuery, state: FSMContext):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await state.clear()
    await edit(cb, "({24})<b>Редактор трейдов</b>\nВыберите категорию:", trade_main_kb("tre", [[btn("Закрыть", "tre_close")]]))


@dp.callback_query(F.data == "tre_fr")
async def tre_fruit(cb: CallbackQuery):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await edit(cb, "({24})<b>Редактор трейдов • Fruit</b>\nВыберите тип:", trade_fruit_kb("tre", "tre_m"))


@dp.callback_query(F.data.regexp(r"^tre_(gp|sk|ot|fn|fp)$"))
async def tre_open(cb: CallbackQuery, state: FSMContext):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await state.clear()
    text, markup = await trade_redact_list(cb.data.removeprefix("tre_"))
    await edit(cb, text, markup)


@dp.callback_query(F.data.startswith("tre_add_"))
async def tre_add(cb: CallbackQuery, state: FSMContext):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    cat = cb.data.removeprefix("tre_add_")
    if cat not in ("gp", "sk", "ot", "fr"):
        await cb.answer()
        return
    await state.set_state(TradeEditSt.name)
    await state.update_data(cat=cat)
    await edit(cb, f"({{24}})<b>Новый предмет • {trade_redact_title(cat)}</b>\nОтправьте название одним сообщением. "
                   "Можно сразу поставить в начале <b>Premium Emoji</b> — он станет иконкой кнопки.\n"
                   "<i>Отмена: /cancel</i>", kb([btn("Отмена", f"tre_{'fn' if cat == 'fr' else cat}")]))


@dp.message(TradeEditSt.name, F.text, ~F.text.startswith("/"))
async def tre_add_msg(msg: Message, state: FSMContext):
    if msg.from_user.id != CREATOR_ID:
        return
    cat = (await state.get_data()).get("cat")
    raw = (msg.text or "").encode("utf-16-le")
    emoji_id = None
    spans = []
    for ent in (msg.entities or []):
        if ent.type == "custom_emoji":
            emoji_id = emoji_id or ent.custom_emoji_id
            spans.append((ent.offset * 2, (ent.offset + ent.length) * 2))
    for a, b in sorted(spans, reverse=True):
        raw = raw[:a] + raw[b:]
    name = re.sub(r"\s+", " ", raw.decode("utf-16-le")).strip()
    if not name or len(name) > 30:
        await reply(msg, "({8})Название — от 1 до 30 символов.")
        return
    async with lock_for("trade_catalog"):
        catalog = await trade_catalog()
        base = "fn" if cat == "fr" else cat
        if any(n.lower() == name.lower() for _k, n in trade_cat_list(catalog, base)):
            await reply(msg, "({8})Такой предмет уже есть.")
            return
        catalog["seq"] = int(catalog.get("seq", 100)) + 1
        item_id = f"{ {'gp': 'g', 'sk': 's', 'ot': 'o', 'fr': 'x'}[cat] }{catalog['seq']}"
        catalog[cat].append({"id": item_id, "name": name})
        await trade_catalog_save(catalog)
        if emoji_id:
            await set_config(f"custom_emoji_trade_{item_id}", emoji_id)
    await state.clear()
    text, markup = await trade_redact_list("fn" if cat == "fr" else cat)
    await say(msg, f"({{20}})Добавлено: <b>{esc(name)}</b>" + ("" if emoji_id else
              "\n<blockquote>Иконку можно задать в /addemoji → «Эмодзи трейдов».</blockquote>"))
    await say(msg, text, markup)


@dp.callback_query(F.data.startswith("tre_i_"))
async def tre_item(cb: CallbackQuery):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, cat, item_id = cb.data.split("_", 3)
    catalog = await trade_catalog()
    name = next((x["name"] for x in catalog.get(cat, []) if x["id"] == item_id), None)
    if name is None:
        await cb.answer("Базовые фрукты и скины удалить нельзя." if cat in ("fr", "sk") else "Предмет уже удалён.", show_alert=True)
        return
    back = "tre_fn" if cat == "fr" else f"tre_{cat}"
    await edit(cb, f"({{14}})Удалить <b>{esc(name)}</b>?",
               kb([btn("({20}) Удалить", f"tre_x_{cat}_{item_id}", style="danger"), btn("Назад", back)]))


@dp.callback_query(F.data.startswith("tre_x_"))
async def tre_delete(cb: CallbackQuery):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, cat, item_id = cb.data.split("_", 3)
    async with lock_for("trade_catalog"):
        catalog = await trade_catalog()
        catalog[cat] = [x for x in catalog.get(cat, []) if x["id"] != item_id]
        await trade_catalog_save(catalog)
        await pool().execute("DELETE FROM config WHERE key=$1", f"custom_emoji_trade_{item_id}")
    text, markup = await trade_redact_list("fn" if cat == "fr" else cat)
    await edit(cb, text, markup)


# ------------------- ПОИСК РЕЙДОВ / ИВЕНТОВ / ТРИАЛОВ -------------------
def result_markup(app, url: str | None) -> InlineKeyboardMarkup:
    rows = []
    if url:
        rows.append([btn("({26}) Перейти к сообщению", url=url)])
    h = help_markup(app)
    if h:
        rows += h.inline_keyboard
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_found(cb: CallbackQuery, title: str, rows, back_cb: str) -> None:
    back = kb([btn("({63}) Назад", back_cb)])
    if not rows:
        await edit(cb, f"{title}\n({{14}}) Подходящих заявок не найдено.", back)
        return
    await edit(cb, f"{title}\nНайдено заявок: <b>{len(rows)}</b>", back)
    chat_id = await main_chat() or 0
    for app in rows:
        await say(cb, await app_text(app), result_markup(app, msg_url(chat_id, app["chat_message_id"])))


@dp.callback_query(F.data == "raid_find")
async def raid_find(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    icons = await fruit_icons()
    buttons = [btn(name, f"rfind_{key}", icon_id=icons.get(key)) for key, (name, _) in RAID_FRUITS.items()]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("({63}) Назад", "menu_raid")])
    await edit(cb, "({39})<b>Поиск рейда</b>\nВыберите фрукт:", InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("rfind_"))
async def raid_find_result(cb: CallbackQuery):
    key = cb.data.removeprefix("rfind_")
    if key not in RAID_FRUITS:
        await cb.answer("Неизвестный фрукт", show_alert=True)
        return
    rows = await pool().fetch(
        "SELECT * FROM applications WHERE kind='raid' AND status<>'closed' AND payload->>'fruit'=$1 "
        "AND user_id<>$2 ORDER BY id DESC LIMIT 5", key, cb.from_user.id)
    await show_found(cb, f"({{39}})<b>Рейды: {esc(RAID_FRUITS[key][0])}</b>", rows, "raid_find")


@dp.callback_query(F.data == "sea_find")
async def sea_find(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = []
    for key, (name, emoji_n) in SEA_EVENTS.items():
        label = f"({{{emoji_n}}}) {name}" if emoji_n else f"••• {name}"
        rows.append([btn(label, f"sfind_{key}")])
    rows.append([btn("({63}) Назад", "menu_sea")])
    await edit(cb, "({39})<b>Поиск морского ивента</b>\nКакой ивент ищете?", InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("sfind_"))
async def sea_find_result(cb: CallbackQuery):
    key = cb.data.removeprefix("sfind_")
    if key not in SEA_EVENTS:
        await cb.answer("Неизвестный ивент", show_alert=True)
        return
    rows = await pool().fetch(
        "SELECT * FROM applications WHERE kind='sea' AND status<>'closed' AND payload->>'event'=$1 "
        "AND user_id<>$2 ORDER BY id DESC LIMIT 5", key, cb.from_user.id)
    await show_found(cb, f"({{39}})<b>Ивенты: {esc(SEA_EVENTS[key][0])}</b>", rows, "sea_find")


@dp.callback_query(F.data == "trial_find")
async def trial_find(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    icons = await race_icons()
    buttons = [btn(name, f"tfind_{key}", icon_id=icons.get(key)) for key, name in RACES]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("({63}) Назад", "menu_trial")])
    await edit(cb, "({39})<b>Поиск триала</b>\nУкажите вашу расу:", InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("tfind_"))
async def trial_find_result(cb: CallbackQuery):
    key = cb.data.removeprefix("tfind_")
    names = dict(RACES)
    if key not in names:
        await cb.answer("Неизвестная раса", show_alert=True)
        return
    rows = await pool().fetch(
        "SELECT * FROM applications WHERE kind='trial' AND status='active' AND payload->>'race'=$1 "
        "AND user_id<>$2 ORDER BY id DESC LIMIT 5", key, cb.from_user.id)
    await show_found(cb, f"({{39}})<b>Свободные триалы: {esc(names[key])}</b>", rows, "trial_find")


# ----------------------- ПОМОЩЬ ПО ЗАЯВКАМ -----------------------
async def delete_later(message: Message, delay: int = 20) -> None:
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except Exception:
        pass


@dp.callback_query(F.data.startswith("apph_"))
async def app_help(cb: CallbackQuery):
    app_id = int(cb.data.split("_")[1])
    app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
    uid = cb.from_user.id
    if not app or app["status"] == "closed":
        await cb.answer("Заявка уже завершена.", show_alert=True)
        return
    if app["user_id"] == uid:
        await cb.answer("Нельзя откликнуться на свою заявку.", show_alert=True)
        return
    if uid in json_payload(app["payload"]).get("helpers", []):
        await cb.answer("Вы уже откликнулись на эту заявку.", show_alert=True)
        return
    sent = await cb.message.reply(
        R("Вы уверены?"),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[sbtn("({20}) Да", f"apphc_{app_id}_{uid}", "success"),
                                                            sbtn("({14}) Нет", f"apphx_{uid}", "danger")]]))
    spawn(_cleanup_later(10, sent))  # не ответили — сообщение исчезает через 10 секунд
    await cb.answer()


@dp.callback_query(F.data.startswith("apphx_"))
async def app_help_cancel(cb: CallbackQuery):
    if cb.from_user.id != int(cb.data.split("_")[1]):
        await cb.answer("Эта кнопка не для вас.", show_alert=True)
        return
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.answer("Отменено")


@dp.callback_query(F.data.startswith("apphc_"))
async def app_help_confirm(cb: CallbackQuery):
    _, app_id, uid = cb.data.split("_")
    app_id, uid = int(app_id), int(uid)
    if cb.from_user.id != uid:
        await cb.answer("Эта кнопка не для вас.", show_alert=True)
        return
    async with lock_for("app", app_id):
        app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
        if not app or app["status"] == "closed":
            await cb.answer("Заявка уже завершена.", show_alert=True)
            return
        payload = json_payload(app["payload"])
        helpers = payload.get("helpers", [])
        if uid in helpers or app["user_id"] == uid:
            await cb.answer("Вы уже откликнулись.", show_alert=True)
            return
        helpers.append(uid)
        payload["helpers"] = helpers
        await pool().execute(
            "UPDATE applications SET payload=$2::jsonb, status='taken', claimed_by=COALESCE(claimed_by,$3), "
            "claimed_at=COALESCE(claimed_at,$4) WHERE id=$1", app_id, json.dumps(payload), uid, now_ts())
    app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
    await _delete_quiet(cb.message)  # сообщение стирается, имя появляется в списке помощников
    await refresh_application_post(app_id)
    urow = await user_row(uid)
    helper = mention(uid, cb.from_user.username, cb.from_user.full_name)
    await dm(app["user_id"], (
        f"{e(19)}На вашу заявку {num(app_id)} откликнулся {helper}.\n"
        f"Roblox: {esc((urow and urow['roblox_username']) or '—')}\n"
        f"<blockquote>Роль/ивент: {esc(app_title(app, payload))}</blockquote>"))
    await cb.answer("Заявка взята")


@dp.callback_query(F.data == "menu_apps")
async def menu_apps(cb: CallbackQuery):
    rows = await pool().fetch(
        "SELECT * FROM applications WHERE user_id=$1 AND status<>'closed' ORDER BY id DESC LIMIT 15", cb.from_user.id)
    if not rows:
        await edit(cb, "({14})У вас нет активных заявок.", back_only())
        return
    lines, buttons = [], []
    for r in rows:
        p = json_payload(r["payload"])
        helpers = p.get("helpers", [])
        if r["kind"] == "sea":
            emoji_n = SEA_EVENTS.get(p.get("event"), ("", 49))[1] or 49
            label = f"{p.get('event_name')} {num(r['id'])}"
        else:
            emoji_n = KIND_EMOJI[r["kind"]]
            label = f"{KIND_TITLE[r['kind']]} {num(r['id'])}"
        if helpers:
            names = []
            for h in helpers:
                k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", h)
                names.append(mention(h, k and k["username"], k and k["full_name"]))
            lines.append(f"{e(emoji_n)} {esc(label)} — заявка взята\n" + "\n".join(names))
        else:
            lines.append(f"{e(emoji_n)} {esc(label)} — активна{e(62)}")
        buttons.append([InlineKeyboardButton(text=f"Завершить заявку {num(r['id'])}", callback_data=f"appf_{r['id']}")])
    buttons.append([BACK()])
    await edit(cb, f"({{73}})<b>Ваши активные заявки</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>",
               InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("appf_"))
async def app_finish(cb: CallbackQuery):
    app_id = int(cb.data.split("_")[1])
    app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
    if not app or app["user_id"] != cb.from_user.id:
        await cb.answer("Это не ваша заявка.", show_alert=True)
        return
    if app["status"] != "closed":
        await close_application(app_id)
    await cb.answer(f"Заявка {num(app_id)} завершена")
    await menu_apps(cb)


# ========================= АКТИВНЫЕ НАРУШЕНИЯ =========================
@dp.callback_query(F.data == "menu_violations")
async def menu_violations(cb: CallbackQuery):
    uid = cb.from_user.id
    warns = await pool().fetch("SELECT * FROM warn_logs WHERE user_id=$1 AND is_active ORDER BY id", uid)
    ban = None
    if await is_banned(uid):
        ban = await pool().fetchrow("SELECT * FROM ban_logs WHERE user_id=$1 ORDER BY id DESC LIMIT 1", uid)
    if not warns and not ban:
        await edit(cb, "({20})У вас нет активных нарушений.", back_only())
        return
    lines, buttons = [], []
    bot_id = B().id
    for i, w in enumerate(warns, 1):
        lines.append(f"<b>Варн {esc(w['warn_number'])} — {i}/{MAX_WARNS}</b>\n<blockquote>{esc(w['reason'])}</blockquote>")
        url = msg_url(w["chat_id"], w["message_id"])
        if url and w["moderator_id"] != bot_id:  # у автоварна кнопки нет
            buttons.append([btn(f"({{26}}) Перейти к сообщению {w['warn_number']}", url=url)])
    if ban:
        lines.append(f"<b>Бан {esc(ban['ban_number'])}</b>\n<blockquote>{esc(ban['reason'])}</blockquote>")
        url = msg_url(ban["chat_id"], ban["message_id"])
        if url and ban["moderator_id"] != bot_id:
            buttons.append([btn(f"({{26}}) Перейти к сообщению {ban['ban_number']}", url=url)])
    buttons.append([BACK()])
    await edit(cb, "({62})<b>Ваши активные нарушения</b>\n" + "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons))


# ============================= АПЕЛЛЯЦИИ =============================
async def appealable(user_id: int) -> list[tuple[str, str, str]]:
    """[(тип, номер, подпись)] — варны не старше 24 ч и последний бан, без поданных апелляций."""
    out = []
    since = now_ts() - APPEAL_WARN_HOURS * 3600
    warns = await pool().fetch(
        """SELECT warn_number FROM warn_logs WHERE user_id=$1 AND is_active AND created_at>=$2
           AND moderator_id<>$3
           AND warn_number NOT IN (SELECT violation_number FROM appeals WHERE user_id=$1 AND violation_type='warn')
           ORDER BY id""", user_id, since, B().id)
    out += [("warn", w["warn_number"], f"({{8}}) Варн {w['warn_number']}") for w in warns]
    if await is_banned(user_id):
        ban = await pool().fetchrow(
            """SELECT ban_number FROM ban_logs WHERE user_id=$1
               AND ban_number NOT IN (SELECT violation_number FROM appeals WHERE user_id=$1 AND violation_type='ban')
               ORDER BY id DESC LIMIT 1""", user_id)
        if ban:
            out.append(("ban", ban["ban_number"], f"({{37}}) Бан {ban['ban_number']}"))
    return out


async def begin_appeal(target, state: FSMContext, user_id: int, kind: str, number: str) -> None:
    """Запускает апелляцию на конкретное наказание (если оно принадлежит пользователю и доступно)."""
    msg = target.message if isinstance(target, CallbackQuery) else target
    table, col = ("warn_logs", "warn_number") if kind == "warn" else ("ban_logs", "ban_number")
    row = await pool().fetchrow(f"SELECT user_id, created_at, moderator_id FROM {table} WHERE {col}=$1", number)
    if not row or row["user_id"] != user_id:
        await say(msg, "({15})Это наказание выдано не вам.")
        return
    if kind == "warn" and row["moderator_id"] == B().id:
        await say(msg, "({14})Апелляция на автоматический варн (автоварн) недоступна.")
        return
    if await pool().fetchval("SELECT 1 FROM appeals WHERE violation_number=$1 AND violation_type=$2", number, kind):
        await say(msg, "({8})Апелляция на это наказание уже подана.")
        return
    if kind == "warn" and now_ts() - row["created_at"] > APPEAL_WARN_HOURS * 3600:
        await say(msg, f"({{14}})Срок подачи апелляции на варн истёк ({APPEAL_WARN_HOURS} часа).")
        return
    await state.set_state(AppealSt.text)
    await state.update_data(kind=kind, number=number)
    await say(msg, "({10})<b>Напишите причину, по которой вы считаете наказание несправедливым.</b>\n<i>Отмена: /cancel</i>")


async def show_appeal_choices(target, user_id: int) -> None:
    items = await appealable(user_id)
    if not items:
        text, markup = "({14})У вас нет наказаний, которые можно обжаловать.", back_only()
    else:
        text = "({10})<b>Выберите наказание, которое хотите обжаловать.</b>"
        rows = [[btn(label, f"apsel_{kind}_{number[1:]}")] for kind, number, label in items]
        rows.append([BACK()])
        markup = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await edit(target, text, markup)
    else:
        await say(target, text, markup)


@dp.message(Command("appeal"))
async def appeal_cmd(msg: Message, state: FSMContext):
    if not await private_only(msg):
        return
    await state.clear()
    await show_appeal_choices(msg, msg.from_user.id)


@dp.callback_query(F.data == "menu_appeal")
async def menu_appeal(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await show_appeal_choices(cb, cb.from_user.id)


@dp.callback_query(F.data.startswith("apsel_"))
async def appeal_select(cb: CallbackQuery, state: FSMContext):
    _, kind, number = cb.data.split("_", 2)
    await cb.answer()
    await begin_appeal(cb, state, cb.from_user.id, kind, "#" + number)


@dp.message(AppealSt.text, F.text, ~F.text.startswith("/"))
async def appeal_text(msg: Message, state: FSMContext):
    data = await state.get_data()
    kind, number = data["kind"], data["number"]
    text = msg.text.strip()[:1000]
    user = msg.from_user
    async with pool().acquire() as conn:
        async with conn.transaction():
            appeal_no = num(await next_number(conn, "appeal_counter"))
            appeal_id = await conn.fetchval(
                """INSERT INTO appeals (appeal_number, user_id, username, violation_number, violation_type, appeal_text, created_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id""", appeal_no, user.id, user.username, number, kind, text, now_ts())
    await state.clear()
    table, col = ("warn_logs", "warn_number") if kind == "warn" else ("ban_logs", "ban_number")
    created = await pool().fetchval(f"SELECT created_at FROM {table} WHERE {col}=$1", number)
    title = "Варн" if kind == "warn" else "Бан"
    who = mention(user.id, user.username, user.full_name)
    card = (f"{E('40.2.36.35.41.41.32.42.43.32.40')}\n<blockquote>{e(44)}Пользователь {who}\nАпелляция {appeal_no}\n{SEP}\n"
            f"{e(10)}Наказание: {title} {number}\n{e(11)} время выдачи {'варна' if kind == 'warn' else 'бана'} {fmt_dt(created)}\n"
            f"ID {user.id}\n{SEP}\n{e(25)}Комментарий\n«{esc(text)}»</blockquote>")
    await to_admin_chat("appeals", card, kb([btn("({20}) Одобрить", f"apd_y_{appeal_id}"), btn("({14}) Отклонить", f"apd_n_{appeal_id}")]))
    await reply(msg, f"{e(17)}<b>Апелляция {appeal_no} отправлена администрации.</b>\n{e(9)}Ожидайте решения.", main_menu())


@dp.callback_query(F.data.startswith("apd_"))
async def appeal_decide(cb: CallbackQuery):
    if not await can_use(cb.from_user.id, "appeals", 2):
        await cb.answer("⛔ У вас нет права рассматривать апелляции.", show_alert=True)
        return
    _, verdict, appeal_id = cb.data.split("_")
    async with lock_for("appeal", int(appeal_id)):
        ap = await pool().fetchrow("SELECT * FROM appeals WHERE id=$1", int(appeal_id))
        if not ap or ap["status"] != "pending":
            await cb.answer("Апелляция уже рассмотрена.", show_alert=True)
            return
        if ap["user_id"] == cb.from_user.id:  # защита: свою апелляцию рассматривать нельзя
            await cb.answer("⛔ Нельзя рассматривать собственную апелляцию. Её рассмотрит другой админ.", show_alert=True)
            return
        approved = verdict == "y"
        await pool().execute("UPDATE appeals SET status=$2 WHERE id=$1", ap["id"], "approved" if approved else "rejected")
    uid = ap["user_id"]
    if approved:
        if ap["violation_type"] == "warn":
            res = await pool().execute("UPDATE warn_logs SET is_active=FALSE, removed_at=$2, removed_reason='appeal' "
                                       "WHERE warn_number=$1 AND is_active", ap["violation_number"], now_ts())
            if res.endswith("1"):
                async with pool().acquire() as conn:
                    await warn_reflow(conn, uid, now_ts())  # предыдущий варн размораживается
                left = await pool().fetchval("UPDATE users SET warns=GREATEST(warns-1,0) WHERE user_id=$1 RETURNING warns", uid)
                await log_action("Снятие варна (апелляция)", cb.from_user.id, uid, ap["username"], None, None,
                                 ap["violation_number"], 0, None, extra=f"Апелляция: {ap['appeal_number']}\n")
                if left is not None and left < 2 and not await is_banned(uid):
                    await unmute_everywhere(uid)
        else:
            await pool().execute("UPDATE users SET banned=FALSE, ban_until=NULL, warns=0 WHERE user_id=$1", uid)
            await pool().execute("UPDATE warn_logs SET is_active=FALSE, removed_at=$2, removed_reason='unban' "
                                 "WHERE user_id=$1 AND is_active", uid, now_ts())
            for chat_id in await target_chats():
                try:
                    await B().unban_chat_member(chat_id, uid, only_if_banned=True)
                except Exception:
                    pass
            await unmute_everywhere(uid)
    mod = mention(cb.from_user.id, cb.from_user.username, cb.from_user.full_name)
    verdict_text = f"{e(20)} <b>Одобрено</b> — {mod}" if approved else f"{e(14)} <b>Отклонено</b> — {mod}"
    try:
        await cb.message.edit_text(cb.message.html_text + "\n\n" + verdict_text, reply_markup=None)
    except Exception:
        pass
    await dm(uid, (f"{e(20)}Ваша апелляция {ap['appeal_number']} одобрена. Наказание {ap['violation_number']} снято." if approved
                   else f"{e(14)}Ваша апелляция {ap['appeal_number']} отклонена."))
    await cb.answer("Готово")


# ================================ РЕПОРТ ================================
@dp.message(Command("report"))
async def report_cmd(msg: Message):
    if not msg.from_user or msg.chat.type not in ("group", "supergroup"):
        await reply(msg, "({8})Команда работает только в группе.")
        return
    target = real_reply(msg)
    if not target or not target.from_user:
        await reply(msg, "({8})Команда /report работает только ответом на сообщение нарушителя.")
        return
    if target.from_user.is_bot:
        await reply(msg, "({14})Нельзя отправить репорт на сообщение бота.")
        return
    if target.from_user.id == msg.from_user.id:
        await reply(msg, "({14})Нельзя отправить репорт на своё сообщение.")
        return
    if await pool().fetchval("SELECT 1 FROM reports WHERE chat_id=$1 AND message_id=$2", msg.chat.id, target.message_id):
        await reply(msg, "<blockquote>Это сообщение уже отправлено на рассмотрение</blockquote>")
        return
    await remember_user(target.from_user)
    try:
        async with pool().acquire() as conn:
            async with conn.transaction():
                number = num(await next_number(conn, "report_counter"))
                await conn.execute(
                    """INSERT INTO reports (report_number, reporter_id, violator_id, chat_id, message_id, reason, created_at)
                       VALUES ($1,$2,$3,$4,$5,$6,$7)""",
                    number, msg.from_user.id, target.from_user.id, msg.chat.id, target.message_id, "Репорт на сообщение", now_ts())
                report_id = await conn.fetchval("SELECT id FROM reports WHERE report_number=$1", number)
    except asyncpg.UniqueViolationError:
        await reply(msg, "<blockquote>Это сообщение уже отправлено на рассмотрение</blockquote>")
        return
    await reply(msg, f"{e(17)}<b>Репорт отправлен администрации.</b>\n<blockquote>Команда администраторов рассмотрит сообщение "
                     "в ближайшее время.\nПосле рассмотрения репорта будут применены меры наказания, если есть нарушение правил."
                     "</blockquote>\nСтатус: в очереди")
    excerpt = (target.text or target.caption or "[медиа без текста]")[:300]
    rep = mention(msg.from_user.id, msg.from_user.username, msg.from_user.full_name)
    vio = mention(target.from_user.id, target.from_user.username, target.from_user.full_name)
    card = (f"{E('1.6.35.36.5.6.4.1')}\n<blockquote>Репорт {number}\nОт: {rep}\nНа: {vio}\n{SEP}\n«{esc(excerpt)}»</blockquote>")
    rows = []
    url = msg_url(msg.chat.id, target.message_id)
    if url:
        rows.append([btn("({26}) Перейти к сообщению", url=url)])
    rows.append([btn("({20}) Рассмотрено", f"rep_done_{report_id}")])
    await to_admin_chat("reports", card, InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("rep_done_"))
async def report_done(cb: CallbackQuery):
    if not await can_use(cb.from_user.id, "reports", 1):
        await cb.answer("⛔ У вас нет права рассматривать репорты.", show_alert=True)
        return
    rid = int(cb.data.split("_")[2])
    row = await pool().fetchrow("SELECT * FROM reports WHERE id=$1", rid)
    if not row or row["status"] != "pending":
        await cb.answer("Репорт уже рассмотрен.", show_alert=True)
        return
    await pool().execute("UPDATE reports SET status='reviewed', reviewed_by=$2 WHERE id=$1", rid, cb.from_user.id)
    mod = mention(cb.from_user.id, cb.from_user.username, cb.from_user.full_name)
    try:
        await cb.message.edit_text(cb.message.html_text + f"\n\n{e(20)} <b>Рассмотрен</b> — {mod}", reply_markup=None)
    except Exception:
        pass
    await dm(row["reporter_id"], f"{e(20)}Ваш репорт {row['report_number']} рассмотрен администрацией.")
    await cb.answer("Готово")


# ============================ ВОПРОС | ОТВЕТ ============================
QUESTION_COOLDOWN = 15 * 60  # вопрос можно задавать раз в 15 минут


async def question_wait(user_id: int) -> int:
    """Сколько секунд осталось до следующего вопроса (0 — можно)."""
    if user_id == CREATOR_ID:
        return 0
    last = await pool().fetchval("SELECT MAX(created_at) FROM questions WHERE user_id=$1", user_id)
    return max(0, int(last) + QUESTION_COOLDOWN - now_ts()) if last else 0


@dp.callback_query(F.data == "menu_question")
async def menu_question(cb: CallbackQuery, state: FSMContext):
    wait = await question_wait(cb.from_user.id)
    if wait:
        await cb.answer(f"⏳ Следующий вопрос можно задать через {-(-wait // 60)} мин.", show_alert=True)
        return
    await state.set_state(QuestionSt.text)
    await state.update_data(prompt_id=cb.message.message_id)  # потом уберём, чтобы в личке был порядок
    await edit(cb, "({60})<b>Вопрос | ответ</b>\nНапишите ваш вопрос одним сообщением.", back_only())


async def question_card_html(q, claimer: str | None = None, answer_html: str | None = None,
                             answered_by: str | None = None, rejected_by: str | None = None) -> str:
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", q["user_id"])
    who = mention(q["user_id"], q["username"], k and k["full_name"])
    title = "Новый вопрос" if not (claimer or answer_html or rejected_by) else "Вопрос"
    text = (f"{e(60)}<b>{title} {q['question_number']}</b>\n{e(44)} {who}\n"
            f"{e(46)} Вопрос:\n<blockquote>«{esc(q['question_text'])}»</blockquote>")
    if answer_html:
        wrapped = answer_html if "<blockquote" in answer_html else f"<blockquote>{answer_html}</blockquote>"
        text += f"\n\n{e(20)} <b>Ответ на вопрос:</b>\n{wrapped}\n<i>Взял и ответил:</i> {answered_by}"
    elif rejected_by:
        text += f"\n\n{e(14)} <b>Отказано:</b> {rejected_by}"
    elif claimer:
        text += f"\n\n🔒 <b>Взял:</b> {claimer}. Отвечает только он."
    return text


def question_markup(q):
    if q["status"] != "pending":
        return None
    reject = btn("({14}) Отказать", f"qrej_{q['id']}", style="danger")
    if not q["claimed_by"]:
        return kb([btn("({60}) Взять вопрос", f"qans_{q['id']}"), reject])
    return kb([btn("({24}) Написать ответ", f"qwrite_{q['id']}"), btn("({63}) Отпустить", f"qrel_{q['id']}")], [reject])


async def person_mention(uid: int) -> str:
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
    return mention(uid, k and k["username"], k and k["full_name"])


async def question_refresh_card(q, **kw) -> None:
    if not q["card_chat"] or not q["card_msg"]:
        return
    try:
        await B().edit_message_text(R(await question_card_html(q, **kw)), chat_id=q["card_chat"],
                                    message_id=q["card_msg"], reply_markup=question_markup(q))
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            LOG.warning("question card edit failed: %s", exc)


@dp.message(QuestionSt.text, F.text, ~F.text.startswith("/"))
async def question_text(msg: Message, state: FSMContext):
    wait = await question_wait(msg.from_user.id)
    if wait:
        await state.clear()
        await reply(msg, f"({{8}})Следующий вопрос можно задать через {-(-wait // 60)} мин.", main_menu())
        return
    data = await state.get_data()
    text = msg.text.strip()[:1000]
    user = msg.from_user
    async with pool().acquire() as conn:
        async with conn.transaction():
            qn = await next_number(conn, "question_counter")
            number = f"#{qn:05d}"
            qid = await conn.fetchval(
                "INSERT INTO questions (question_number, user_id, username, question_text, created_at) VALUES ($1,$2,$3,$4,$5) RETURNING id",
                number, user.id, user.username, text, now_ts())
    await state.clear()
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", qid)
    card = await to_admin_chat("questions", await question_card_html(q), question_markup(q))
    # порядок в личке: убираем приглашение и сообщение с вопросом, остаётся одна короткая отметка
    await _delete_quiet(msg)
    if data.get("prompt_id"):
        try:
            await B().delete_message(msg.chat.id, data["prompt_id"])
        except Exception:
            pass
    conf = await msg.answer(R(f"{e(17)}<b>Вопрос {number} отправлен администрации.</b>\n"
                              "Ответ придёт сюда одним сообщением."), reply_markup=main_menu())
    await pool().execute("UPDATE questions SET dm_msg=$2, card_chat=$3, card_msg=$4 WHERE id=$1", qid, conf.message_id,
                         card.chat.id if card else None, card.message_id if card else None)


async def start_answering(cb: CallbackQuery, state: FSMContext, q) -> None:
    await state.set_state(AnswerSt.text)
    hint = await cb.message.reply(R(f"({{24}})Напишите ответ на вопрос {q['question_number']} следующим сообщением. "
                                    "Я скопирую его как есть, а ваше сообщение уберу.\n<i>Отмена: /cancel</i>"))
    await state.update_data(qid=q["id"], hint_id=hint.message_id, hint_chat=hint.chat.id)


@dp.callback_query(F.data.startswith("qans_"))
async def question_take(cb: CallbackQuery, state: FSMContext):
    if not await can_use(cb.from_user.id, "questions", 2):
        await cb.answer("⛔ У вас нет права отвечать на вопросы.", show_alert=True)
        return
    qid = int(cb.data.split("_")[1])
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", qid)
    if not q or q["status"] != "pending":
        await cb.answer("На этот вопрос уже ответили.", show_alert=True)
        return
    res = await pool().execute("UPDATE questions SET claimed_by=$2, claimed_at=$3 "
                               "WHERE id=$1 AND status='pending' AND claimed_by IS NULL", qid, cb.from_user.id, now_ts())
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", qid)
    if q["claimed_by"] != cb.from_user.id:  # взял другой — перебить нельзя
        k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", q["claimed_by"])
        who = (k and (k["full_name"] or (k["username"] and f"@{k['username']}"))) or str(q["claimed_by"])
        await cb.answer(f"Этот вопрос уже взял(а) {who}. Перебить нельзя.", show_alert=True)
        return
    await question_refresh_card(q, claimer=await person_mention(cb.from_user.id))
    await cb.answer("Вы взяли вопрос.")
    await start_answering(cb, state, q)


@dp.callback_query(F.data.startswith("qwrite_"))
async def question_write(cb: CallbackQuery, state: FSMContext):
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", int(cb.data.split("_")[1]))
    if not q or q["status"] != "pending":
        await cb.answer("На этот вопрос уже ответили.", show_alert=True)
        return
    if q["claimed_by"] != cb.from_user.id:
        await cb.answer("Отвечать может только админ, который взял вопрос.", show_alert=True)
        return
    await cb.answer()
    await start_answering(cb, state, q)


@dp.callback_query(F.data.startswith("qrej_"))
async def question_reject(cb: CallbackQuery, state: FSMContext):
    if not await can_use(cb.from_user.id, "questions", 2):
        await cb.answer("⛔ У вас нет права отвечать на вопросы.", show_alert=True)
        return
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", int(cb.data.split("_")[1]))
    if not q or q["status"] != "pending":
        await cb.answer("На этот вопрос уже ответили.", show_alert=True)
        return
    if q["claimed_by"] and cb.from_user.id not in (q["claimed_by"], CREATOR_ID):
        await cb.answer("Вопрос взял другой админ — отказать может только он.", show_alert=True)
        return
    await pool().execute("UPDATE questions SET status='rejected', answered_by=$2 WHERE id=$1", q["id"], cb.from_user.id)
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", q["id"])
    mod = mention(cb.from_user.id, cb.from_user.username, cb.from_user.full_name)
    await question_refresh_card(q, rejected_by=mod)
    data = await state.get_data()
    if data.get("hint_id"):
        try:
            await B().delete_message(data["hint_chat"], data["hint_id"])
        except Exception:
            pass
    if cb.from_user.id == q["claimed_by"]:
        await state.clear()
    if q["dm_msg"]:
        try:
            await B().delete_message(q["user_id"], q["dm_msg"])
        except Exception:
            pass
    await dm(q["user_id"], f"{e(14)}<b>Вопрос {q['question_number']} отклонён.</b>\n"
                           "Администрация не будет на него отвечать. Если нужно — сформулируйте иначе и задайте снова.", main_menu())
    await cb.answer("Отказано")


@dp.callback_query(F.data.startswith("qrel_"))
async def question_release(cb: CallbackQuery, state: FSMContext):
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", int(cb.data.split("_")[1]))
    if not q or q["status"] != "pending":
        await cb.answer("На этот вопрос уже ответили.", show_alert=True)
        return
    if cb.from_user.id not in (q["claimed_by"], CREATOR_ID):
        await cb.answer("Отпустить вопрос может только тот, кто его взял (или создатель).", show_alert=True)
        return
    was_claimer = q["claimed_by"]
    await pool().execute("UPDATE questions SET claimed_by=NULL, claimed_at=NULL WHERE id=$1", q["id"])
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", q["id"])
    await question_refresh_card(q)
    if cb.from_user.id == was_claimer:
        await state.clear()
    await cb.answer("Вопрос свободен.")


@dp.message(AnswerSt.text, F.text, ~F.text.startswith("/"))
async def question_answer_text(msg: Message, state: FSMContext):
    data = await state.get_data()
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", data["qid"])
    if not q or q["status"] != "pending":
        await state.clear()
        await _delete_quiet(msg)
        sent = await msg.answer(R("({8})На этот вопрос уже ответили."), **thread_kwargs(msg))
        spawn(_cleanup_later(8, sent))
        return
    if q["claimed_by"] != msg.from_user.id:  # защита: ответ принимается только от того, кто взял
        await state.clear()
        await _delete_quiet(msg)
        sent = await msg.answer(R("({8})Этот вопрос взял другой админ — отвечать может только он."), **thread_kwargs(msg))
        spawn(_cleanup_later(8, sent))
        return
    if len(msg.text) > 1500:
        await reply(msg, "({8})Ответ слишком длинный (максимум 1500 символов). Сократите и отправьте снова.")
        return
    await state.clear()
    answer_html = msg.html_text.strip()  # как написал админ: Premium Emoji, цитаты, ссылки
    await pool().execute("UPDATE questions SET status='answered', answered_by=$2, answer_text=$3 WHERE id=$1",
                         q["id"], msg.from_user.id, answer_html)
    q = await pool().fetchrow("SELECT * FROM questions WHERE id=$1", q["id"])
    mod = mention(msg.from_user.id, msg.from_user.username, msg.from_user.full_name)
    # в админ-чате ответ перенесён в карточку вопроса, а сообщение админа и подсказка убраны
    await _delete_quiet(msg)
    if data.get("hint_id"):
        try:
            await B().delete_message(data["hint_chat"], data["hint_id"])
        except Exception:
            pass
    await question_refresh_card(q, answer_html=answer_html, answered_by=mod)
    # в личке: убираем отметку «вопрос отправлен», приходит один аккуратный ответ
    if q["dm_msg"]:
        try:
            await B().delete_message(q["user_id"], q["dm_msg"])
        except Exception:
            pass
    wrapped = answer_html if "<blockquote" in answer_html else f"<blockquote>{answer_html}</blockquote>"
    sent = await dm(q["user_id"], f"{e(60)}<b>Ответ на ваш вопрос {q['question_number']}</b>\n"
                                  f"<blockquote>«{esc(q['question_text'])}»</blockquote>\n"
                                  f"<b>Ответ на вопрос:</b>\n{wrapped}\n<i>Ответил(а): {esc(msg.from_user.full_name)}</i>",
                    main_menu())
    if not sent:
        warn = await msg.answer(R("({8})Ответ записан в карточке, но отправить его пользователю не удалось: он не запускал бота."),
                                **thread_kwargs(msg))
        spawn(_cleanup_later(20, warn))


# ============================ PREMIUM EMOJI ============================
def custom_emoji_id_of(msg: Message) -> str | None:
    for ent in (msg.entities or []):
        if ent.type == "custom_emoji" and ent.custom_emoji_id:
            return ent.custom_emoji_id
    return None


def emoji_center_markup() -> InlineKeyboardMarkup:
    return kb(
        [InlineKeyboardButton(text="🍎 Эмодзи фруктов", callback_data="em_fruits")],
        [InlineKeyboardButton(text="🔲 Эмодзи Permanent фруктов", callback_data="em_perm")],
        [InlineKeyboardButton(text="🎨 Эмодзи скинов фруктов", callback_data="em_skins")],
        [InlineKeyboardButton(text="⚔️ Эмодзи мечей", callback_data="em_sw"),
         InlineKeyboardButton(text="🔫 Эмодзи оружий", callback_data="em_wp")],
        [InlineKeyboardButton(text="🥋 Эмодзи стилей боя", callback_data="em_st")],
        [InlineKeyboardButton(text="🔴 Эмодзи профиля (титулы, достижения)", callback_data="em_pf")],
        [InlineKeyboardButton(text="🔁 Эмодзи трейдов (gamepass/прочее)", callback_data="em_trade")],
        [InlineKeyboardButton(text="📋 Установленные эмодзи", callback_data="em_list")],
        [InlineKeyboardButton(text="🗑 Сбросить эмодзи фруктов", callback_data="em_reset")],
        [btn("Назад", "em_close")],
    )


EMOJI_CENTER_TEXT = "🎨 <b>Центр Premium Emoji DuoSup</b>\nВыберите раздел:"


@dp.message(Command("addemoji"))
async def addemoji_cmd(msg: Message, state: FSMContext):
    if not await redact_zone(msg):
        return
    await state.clear()
    await msg.answer(EMOJI_CENTER_TEXT, reply_markup=emoji_center_markup())


def creator_cb(cb: CallbackQuery) -> bool:
    return cb.from_user.id == CREATOR_ID


@dp.callback_query(F.data == "em_close")
async def em_close(cb: CallbackQuery, state: FSMContext):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await state.clear()
    if cb.message.chat.type == "private":
        await edit(cb, MAIN_TEXT, main_menu())
    else:
        await cb.message.delete()


@dp.callback_query(F.data.in_({"em_fruits", "em_races"}))
async def em_start(cb: CallbackQuery, state: FSMContext):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    fruits = cb.data == "em_fruits"
    await state.set_state(EmojiSt.fruit if fruits else EmojiSt.race)
    await state.update_data(idx=0)
    await cb.message.edit_text(emoji_prompt(fruits, 0))
    await cb.answer()


@dp.callback_query(F.data == "em_dragon")
async def em_dragon(cb: CallbackQuery, state: FSMContext):
    """Два физических Dragon (West, East) — идут в конце списка EMOJI_FRUITS."""
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    idx = next(i for i, (k, _) in enumerate(EMOJI_FRUITS) if k == "dragon_west")
    await state.set_state(EmojiSt.fruit)
    await state.update_data(idx=idx)
    await cb.message.edit_text(emoji_prompt(True, idx))
    await cb.answer()


@dp.callback_query(F.data == "em_magnet")
async def em_magnet(cb: CallbackQuery, state: FSMContext):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    idx = next(i for i, (k, _) in enumerate(FRUITS) if k == "magnet")
    await state.set_state(EmojiSt.fruit)
    await state.update_data(idx=idx, only=True)
    await cb.message.edit_text(emoji_prompt(True, idx))
    await cb.answer()


def emoji_prompt(fruits: bool, idx: int) -> str:
    items = EMOJI_FRUITS if fruits else RACES
    key, name = items[idx]
    head = "🍎 <b>Настройка Premium Emoji фруктов</b>" if fruits else "🧬 <b>Настройка Premium Emoji рас</b>"
    src = "\nОтправьте одним сообщением <b>Premium Emoji</b> из набора BloxFruitEmodge." if fruits else \
        "\nОтправьте одним сообщением <b>Premium Emoji</b> — он будет на кнопке расы и в заявках."
    return (f"{head}\n{SEP}\nЭмодзи <b>{idx + 1}/{len(items)}</b>\n{'Фрукт' if fruits else 'Раса'}: <b>{esc(name)}</b>{src}\n"
            "Пропустить: отправьте <code>-</code>\nДля отмены: /cancel")


async def emoji_save(msg: Message, state: FSMContext, fruits: bool) -> None:
    if msg.from_user.id != CREATOR_ID:
        return
    items = EMOJI_FRUITS if fruits else RACES
    data = await state.get_data()
    idx = data.get("idx", 0)
    only = bool(data.get("only"))
    key, name = items[idx]
    if (msg.text or "").strip() != "-":
        emoji_id = custom_emoji_id_of(msg)
        if not emoji_id:
            await reply(msg, "({8})Это не Premium Emoji. Отправьте именно премиум-эмодзи или <code>-</code> чтобы пропустить.")
            return
        await set_config(f"custom_emoji_{'fruit' if fruits else 'race'}_{key}", emoji_id)
        await refresh_icon_cache()
    if only:  # режим «только один фрукт» (Magnet)
        await state.clear()
        await reply(msg, f"({{20}})Premium Emoji для <b>{esc(name)}</b> сохранён.", emoji_center_markup())
        return
    idx += 1
    if idx >= len(items):
        await state.clear()
        await reply(msg, f"({{20}})Все {len(items)} Premium Emoji {'фруктов' if fruits else 'рас'} сохранены.", emoji_center_markup())
        return
    await state.update_data(idx=idx)
    await msg.answer(emoji_prompt(fruits, idx))


@dp.message(EmojiSt.fruit, F.text)
async def em_fruit_msg(msg: Message, state: FSMContext):
    if (msg.text or "").startswith("/") and msg.text.strip() != "-":
        return
    await emoji_save(msg, state, True)


@dp.message(EmojiSt.race, F.text)
async def em_race_msg(msg: Message, state: FSMContext):
    if (msg.text or "").startswith("/") and msg.text.strip() != "-":
        return
    await emoji_save(msg, state, False)


async def emoji_trade_items(only: str | None = None) -> list[tuple[str, str, str]]:
    """Предметы трейда: (id, название, категория). only="sk" — только скины; иначе всё, кроме скинов."""
    catalog = await trade_catalog()
    if only == "pf":
        return [(k, n, "Профиль") for k, n in PROFILE_CUSTOM]
    if only in ("sw", "wp", "st"):
        src = {"sw": GD.SWORDS, "wp": GD.WEAPONS, "st": GD.STYLES}[only]
        return [(f"{only}_{k}", n, {"sw": "Меч", "wp": "Оружие", "st": "Стиль боя"}[only]) for k, n, _p in src]
    if only == "sk":
        return [(i, n, "Skin") for i, n in trade_cat_list(catalog, "sk")]
    out = []
    for cat, title in (("gp", "Gamepass"), ("ot", "Прочее"), ("fr", "Fruit")):
        out += [(x["id"], x["name"], title) for x in catalog[cat]
                if not (cat == "fr" and x["name"].strip().lower() in TRADE_HIDDEN_CATALOG)]
    return out


async def emoji_perm_items() -> list[tuple[str, str]]:
    """Все фрукты трейда (базовые + добавленные в /redacttrade) для эмодзи Permanent."""
    return trade_cat_list(await trade_catalog(), "fp")


def emoji_perm_prompt(items: list, idx: int) -> str:
    _k, name = items[idx]
    return (f"🔲 <b>Premium Emoji Permanent фруктов</b>\n{SEP}\nЭмодзи <b>{idx + 1}/{len(items)}</b>\n"
            f"Фрукт: <b>{esc(name)}</b> (Permanent)\nОтправьте одним сообщением <b>Premium Emoji</b>.\n"
            "Пропустить: отправьте <code>-</code> (останется эмодзи обычного фрукта)\nДля отмены: /cancel")


@dp.callback_query(F.data == "em_perm")
async def em_perm_start(cb: CallbackQuery, state: FSMContext):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    items = await emoji_perm_items()
    await state.set_state(EmojiSt.perm)
    await state.update_data(idx=0)
    await cb.message.edit_text(emoji_perm_prompt(items, 0))
    await cb.answer()


@dp.callback_query(F.data == "em_perm_dragon")
async def em_perm_dragon(cb: CallbackQuery, state: FSMContext):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    items = await emoji_perm_items()
    idx = next(i for i, (k, _) in enumerate(items) if k == "dragon")
    await state.set_state(EmojiSt.perm)
    await state.update_data(idx=idx, only=True)
    await cb.message.edit_text(emoji_perm_prompt(items, idx))
    await cb.answer()


@dp.message(EmojiSt.perm, F.text)
async def em_perm_msg(msg: Message, state: FSMContext):
    if msg.from_user.id != CREATOR_ID:
        return
    if (msg.text or "").startswith("/") and msg.text.strip() != "-":
        return
    items = await emoji_perm_items()
    idx = (await state.get_data()).get("idx", 0)
    if idx >= len(items):
        await state.clear()
        return
    key, _name = items[idx]
    if (msg.text or "").strip() != "-":
        emoji_id = custom_emoji_id_of(msg)
        if not emoji_id:
            await reply(msg, "({8})Это не Premium Emoji. Отправьте именно премиум-эмодзи или <code>-</code> чтобы пропустить.")
            return
        await set_config(f"custom_emoji_perm_{key}", emoji_id)
    if (await state.get_data()).get("only"):  # режим «только Permanent Dragon»
        await state.clear()
        await reply(msg, "({20})Premium Emoji для <b>Dragon (Permanent)</b> сохранён.", emoji_center_markup())
        return
    idx += 1
    if idx >= len(items):
        await state.clear()
        await reply(msg, f"({{20}})Все {len(items)} Premium Emoji Permanent фруктов пройдены.", emoji_center_markup())
        return
    await state.update_data(idx=idx)
    await msg.answer(emoji_perm_prompt(items, idx))


@dp.callback_query(F.data.in_({"em_trade", "em_skins", "em_sw", "em_wp", "em_st", "em_pf"}))
async def em_trade_start(cb: CallbackQuery, state: FSMContext):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    only = {"em_skins": "sk", "em_sw": "sw", "em_wp": "wp", "em_st": "st", "em_pf": "pf"}.get(cb.data)
    items = await emoji_trade_items(only)
    if not items:
        await cb.answer("Сначала добавьте предметы в /redacttrade.", show_alert=True)
        return
    await state.set_state(EmojiSt.trade)
    await state.update_data(idx=0, only=only)
    await cb.message.edit_text(emoji_trade_prompt(items, 0))
    await cb.answer()


def emoji_trade_prompt(items: list, idx: int) -> str:
    item_id, name, title = items[idx]
    return (f"🔁 <b>Premium Emoji трейдов</b>\n{SEP}\nЭмодзи <b>{idx + 1}/{len(items)}</b>\n"
            f"{title}: <b>{esc(name)}</b>\nОтправьте одним сообщением <b>Premium Emoji</b> — он будет на кнопке предмета.\n"
            "Пропустить: отправьте <code>-</code>\nДля отмены: /cancel")


@dp.message(EmojiSt.trade, F.text)
async def em_trade_msg(msg: Message, state: FSMContext):
    if msg.from_user.id != CREATOR_ID:
        return
    if (msg.text or "").startswith("/") and msg.text.strip() != "-":
        return
    st = await state.get_data()
    items = await emoji_trade_items(st.get("only"))
    idx = st.get("idx", 0)
    if idx >= len(items):
        await state.clear()
        return
    item_id, name, _title = items[idx]
    if (msg.text or "").strip() != "-":
        emoji_id = custom_emoji_id_of(msg)
        if not emoji_id:
            await reply(msg, "({8})Это не Premium Emoji. Отправьте именно премиум-эмодзи или <code>-</code> чтобы пропустить.")
            return
        prefix = "custom_emoji_profile_" if st.get("only") == "pf" else "custom_emoji_trade_"
        await set_config(f"{prefix}{item_id}", emoji_id)
    idx += 1
    if idx >= len(items):
        await state.clear()
        await reply(msg, f"({{20}})Готово: пройдено предметов — {len(items)}.", emoji_center_markup())
        return
    await state.update_data(idx=idx)
    await msg.answer(emoji_trade_prompt(items, idx))


@dp.callback_query(F.data == "em_list")
async def em_list(cb: CallbackQuery):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    f_icons, r_icons = await fruit_icons(), await race_icons()
    lines = ["📋 <b>Установленные Premium Emoji</b>", SEP, "<b>🍎 Фрукты:</b>"]
    lines += [f"{custom_emoji_html(f_icons[k], '🍎')} {esc(n)}" for k, n in EMOJI_FRUITS if k in f_icons] or ["— пока нет"]
    lines.append(f"Установлено: <b>{sum(1 for k, _ in EMOJI_FRUITS if k in f_icons)}/{len(EMOJI_FRUITS)}</b>")
    lines.append("\n<b>🧬 Расы:</b>")
    for k, n in RACES:
        lines.append(f"{custom_emoji_html(r_icons.get(k), '▫️')} {esc(n)}")
    t_icons = await trade_icons()
    perm_set = [n for k, n in await emoji_perm_items() if ("perm_" + k) in t_icons]
    lines.append(f"\n<b>🔲 Permanent фруктов:</b> {len(perm_set)}/{len(await emoji_perm_items())}")
    sk_items = await emoji_trade_items("sk")
    lines.append(f"\n<b>🎨 Скины фруктов:</b> {sum(1 for i, _n, _t in sk_items if i in t_icons)}/{len(sk_items)}")
    for only, title in (("sw", "🗡 Мечи"), ("wp", "🔫 Оружия"), ("st", "🥋 Стили боя")):
        g_items = await emoji_trade_items(only)
        lines.append(f"\n<b>{title}:</b> {sum(1 for i, _n, _t in g_items if i in t_icons)}/{len(g_items)}")
    p_icons = await profile_icons()
    lines.append("\n<b>🔴 Профиль:</b> " + " ".join(
        f"{custom_emoji_html(p_icons.get(k), '🔴')} {esc(n)}" for k, n in PROFILE_CUSTOM))
    t_items = await emoji_trade_items()
    if t_items:
        lines.append("\n<b>🔁 Трейды:</b>")
        lines += [f"{custom_emoji_html(t_icons.get(i), '▫️')} {esc(n)}" for i, n, _t in t_items]
    await cb.message.edit_text("\n".join(lines), reply_markup=kb([btn("Назад", "em_back")]))
    await cb.answer()


@dp.callback_query(F.data == "em_back")
async def em_back(cb: CallbackQuery):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await cb.message.edit_text(EMOJI_CENTER_TEXT, reply_markup=emoji_center_markup())
    await cb.answer()


@dp.callback_query(F.data == "em_reset")
async def em_reset(cb: CallbackQuery):
    if not creator_cb(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await pool().execute("DELETE FROM config WHERE key LIKE 'custom_emoji_fruit_%'")
    await refresh_icon_cache()
    await cb.answer("Эмодзи фруктов сброшены до вшитых в код", show_alert=True)


# ============================== НАГРАДЫ ==============================
MAX_AWARDS = 20


@dp.message(F.text.regexp(r"(?i)^\s*наградить(?:\s|$)"))
async def award_cmd(msg: Message):
    """Ответом на сообщение: «Наградить <название>» — награда появляется в профиле."""
    if not msg.from_user or not await can_use(msg.from_user.id, "award", 1):
        return  # обычные участники пишут это в разговоре — не реагируем
    if not await mod_group(msg):
        return
    award = re.sub(r"(?i)^\s*наградить\s*", "", msg.text or "").strip()
    target_msg = real_reply(msg)
    if not target_msg or not target_msg.from_user or not award:
        await reply(msg, "({8})<b>Ошибка выдачи награды</b>\n<blockquote>Ответьте на сообщение участника и напишите:\n"
                         "<i>Наградить &lt;название награды&gt;</i></blockquote>")
        return
    target = target_msg.from_user
    if target.is_bot:
        await reply(msg, "({14})Нельзя наградить бота.")
        return
    if target.id == msg.from_user.id:
        await reply(msg, "({14})Нельзя наградить самого себя.")
        return
    if len(award) > 40:
        await reply(msg, "({8})Название награды — не длиннее 40 символов.")
        return
    await remember_user(target)
    async with lock_for("award", target.id):
        row = await user_row(target.id)
        current = [x.strip() for x in ((row and row["achievements"]) or "").split("\n") if x.strip()]
        if any(x.lower() == award.lower() for x in current):
            await reply(msg, "({8})У участника уже есть такая награда.")
            return
        if len(current) >= MAX_AWARDS:
            await reply(msg, f"({{8}})У участника уже максимум наград ({MAX_AWARDS}).")
            return
        current.append(award)
        await pool().execute("UPDATE users SET achievements=$2 WHERE user_id=$1", target.id, "\n".join(current))
    await reply(msg, f"{e(72)} {mention(target.id, target.username, target.full_name)} получает награду: "
                     f"<b>«{esc(award)}»</b>")


# =================== ПРИВАТНЫЙ ТЕКСТ БЕЗ СОСТОЯНИЯ ===================
@dp.message(StateFilter(None), F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def private_text(msg: Message):
    if await open_answer_filter(msg):  # развёрнутый вопрос теста набора
        await search_open_answer(msg)
        return
    row = await user_row(msg.from_user.id)
    if row and row["roblox_prompt_pending"]:
        if await save_roblox(msg):
            await reply(msg, f"({{20}})Ник Roblox сохранён: <b>{esc(msg.text.strip())}</b>", main_menu())
        return
    await say(msg, MAIN_TEXT, reply_menu(1))


# ================================ СТОК ================================
import aiohttp

# Источник данных (Railway Variables). Без STOCK_API_URL автосток выключен, остаётся ручная /stock.
STOCK_API_URL = os.getenv("STOCK_API_URL", "").strip()
STOCK_API_KEY = os.getenv("STOCK_API_KEY", "").strip()


def _load_stock_accounts() -> list[dict]:
    """Аккаунт 1 = STOCK_API_URL/KEY, запасные = STOCK_API_URL_2/KEY_2 … STOCK_API_URL_5/KEY_5."""
    found = []
    for n in range(1, 6):
        suffix = "" if n == 1 else f"_{n}"
        url = os.getenv(f"STOCK_API_URL{suffix}", "").strip()
        if url:
            found.append({"n": n, "url": url, "key": os.getenv(f"STOCK_API_KEY{suffix}", "").strip()})
    return found


STOCK_ACCOUNTS = _load_stock_accounts()
STOCK_API_KEY_HEADER = os.getenv("STOCK_API_KEY_HEADER", "X-API-Key").strip() or "X-API-Key"
STOCK_POLL_SECONDS = max(60, env_int("STOCK_POLL_SECONDS", 14400))  # запасной интервал, если источник не отдаёт время смены
STOCK_MONTHLY_LIMIT = env_int("STOCK_MONTHLY_LIMIT", 190)  # лимит запросов НА КАЖДЫЙ аккаунт (у бесплатного плана Parse их 200)
STOCK_FULL_MODE = os.getenv("STOCK_FULL_MODE", "").strip().lower() in ("1", "true", "yes")  # проверять каждые 2 часа, пока хватает лимита
STOCK_DELAY_SECONDS = max(0, env_int("STOCK_DELAY_SECONDS", 120))    # сколько ждать после смены стока до проверки (если источник обновляется с задержкой)
STOCK_RETRY_SECONDS = max(60, env_int("STOCK_RETRY_SECONDS", 300))  # повтор, если после смены данные ещё старые
STOCK_RETRY_TRIES = max(1, env_int("STOCK_RETRY_TRIES", 3))         # сколько раз повторять (каждый повтор = 1 кредит)
STOCK_MIN_ITEMS = 3  # меньше фруктов — считаем ответ источника сбойным и ничего не публикуем
STOCK_NEXT_HOURS = {"normal": 4, "mirage": 2}
_stock_task = None

# Цены в Beli. Если источник отдаёт свою цену — берётся она. Таблицу можно править.
PRICES = {
    "rocket": 5000, "spin": 7500, "blade": 30000, "spring": 60000, "bomb": 80000, "smoke": 100000,
    "spike": 180000, "flame": 250000, "ice": 350000, "sand": 420000, "dark": 500000, "eagle": 550000,
    "diamond": 600000, "light": 650000, "rubber": 750000, "ghost": 940000, "magma": 960000,
    "quake": 1000000, "buddha": 1200000, "love": 1300000, "creation": 1400000, "spider": 1500000,
    "sound": 1700000, "phoenix": 1800000, "portal": 1900000, "lightning": 2100000, "pain": 2300000,
    "blizzard": 2400000, "gravity": 2500000, "mammoth": 2700000, "trex": 2700000, "dough": 2800000,
    "shadow": 2900000, "venom": 3000000, "control": 3200000, "gas": 3200000, "spirit": 3400000,
    "tiger": 5000000, "yeti": 5000000, "kitsune": 8000000, "dragon": 15000000,
    "dragon_west": 15000000, "dragon_east": 15000000,
}


def _norm(value) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


FRUIT_BY_NAME: dict[str, str] = {_norm(name): key for key, name in FRUITS}
FRUIT_BY_NAME.update({_norm(key): key for key, _ in FRUITS})
FRUIT_BY_NAME.update({"leopard": "tiger", "trex": "trex", "tyrannosaurus": "trex"})

NAME_KEYS = ("name", "fruit", "fruitName", "fruit_name", "title", "displayName")
PRICE_KEYS = ("money_price", "price", "beli", "cost", "money", "priceBeli", "price_beli")


def _lookup(name) -> str | None:
    n = _norm(name)
    key = FRUIT_BY_NAME.get(n) or FRUIT_BY_NAME.get(n.removesuffix("fruit"))
    if key:
        return key
    first = re.split(r"[-\s]+", str(name).strip())[0]  # «Kitsune-Kitsune Fruit» -> «Kitsune»
    return FRUIT_BY_NAME.get(_norm(first))


def _to_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        digits = re.sub(r"[^\d]", "", value)
        return int(digits) if digits else None
    return None


def _parse_item(item, fallback_name=None):
    name, price = fallback_name, None
    if isinstance(item, str):
        name = item
    elif isinstance(item, dict):
        for k in NAME_KEYS:
            if isinstance(item.get(k), str):
                name = item[k]
                break
        for k in PRICE_KEYS:
            v = item.get(k)
            if isinstance(v, dict):
                v = v.get("beli") or v.get("Beli") or v.get("price")
            price = _to_int(v)
            if price is not None:
                break
    elif fallback_name is not None:
        price = _to_int(item)
    key = _lookup(name) if name else None
    return (key, price) if key else None


def _items(value) -> list:
    out: list = []
    if isinstance(value, list):
        out = [x for x in (_parse_item(i) for i in value) if x]
    elif isinstance(value, dict):
        for inner in ("fruits", "items", "stock", "list", "data"):
            if isinstance(value.get(inner), (list, dict)):
                out = _items(value[inner])
                if out:
                    return out
        out = [x for x in (_parse_item(i, fallback_name=n) for n, i in value.items()) if x]
    seen, res = set(), []
    for key, price in out:
        if key not in seen:
            seen.add(key)
            res.append((key, price))
    return res


def extract_stock(data) -> dict[str, list]:
    """Ищет в JSON источника списки обычного и миражного стока. -> {'normal': [(ключ, цена|None)], 'mirage': [...]}."""
    found: dict[str, list] = {}

    def kind_of(label):
        low = str(label).lower()
        if any(w in low for w in ("previous", "prev", "old", "last")):
            return None  # прошлый сток не берём
        if "mirage" in low or "advanced" in low:
            return "mirage"
        if "normal" in low or "regular" in low:
            return "normal"
        return None

    def walk(obj, kind=None):
        if isinstance(obj, dict):
            for k, v in obj.items():
                sub = kind_of(k) or kind
                if sub and sub not in found and isinstance(v, (list, dict)):
                    items = _items(v)
                    if items:
                        found[sub] = items
                        continue
                walk(v, sub)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, kind)

    walk(data)
    return found


def extract_resets(data) -> dict[str, int]:
    """Время следующей смены стока (unix) из ответа источника: {'normal': ..., 'mirage': ...}."""
    out: dict[str, int] = {}

    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                low = str(k).lower()
                if low.endswith("resets_at_epoch") and isinstance(v, (int, float)):
                    kind = "mirage" if "mirage" in low else "normal" if "normal" in low else None
                    if kind:
                        out[kind] = int(v)
                else:
                    walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)
    return out


def _month_key(prefix: str) -> str:
    return f"{prefix}_{datetime.now(timezone.utc):%Y%m}"


class StockCreditsOut(Exception):
    """У текущего аккаунта Parse.bot закончились кредиты."""


class StockAllExhausted(Exception):
    """Кредиты закончились на всех аккаунтах."""


def _calls_key(acc: int) -> str:
    return _month_key("stock_calls") if acc == 1 else _month_key(f"stock_calls_a{acc}")


async def stock_current_acc() -> int:
    n = int(await get_config("stock_acc") or 1)
    return n if any(a["n"] == n for a in STOCK_ACCOUNTS) else STOCK_ACCOUNTS[0]["n"]


async def stock_calls_used(acc: int | None = None) -> int:
    if acc is None:
        acc = await stock_current_acc()
    return int(await get_config(_calls_key(acc)) or 0)


async def stock_count_call(acc: int | None = None) -> None:
    if acc is None:
        acc = await stock_current_acc()
    await set_config(_calls_key(acc), await stock_calls_used(acc) + 1)


async def _acc_usable(acc: dict) -> bool:
    if await get_config(_month_key(f"stock_dead_a{acc['n']}")):
        return False  # источник сам сказал, что кредиты кончились (до начала следующего месяца)
    return await stock_calls_used(acc["n"]) < STOCK_MONTHLY_LIMIT


async def pick_account() -> dict | None:
    """Текущий аккаунт, а если его кредиты кончились — следующий по кругу (1→2→3→4→1). None — не осталось ни одного."""
    if not STOCK_ACCOUNTS:
        return None
    async with lock_for("stock_acc"):
        order = sorted(STOCK_ACCOUNTS, key=lambda a: a["n"])
        current = await stock_current_acc()
        start = next(i for i, a in enumerate(order) if a["n"] == current)
        for step in range(len(order)):
            acc = order[(start + step) % len(order)]
            if await _acc_usable(acc):
                if acc["n"] != current:
                    await set_config("stock_acc", acc["n"])
                    await dm(CREATOR_ID, f"{e(8)} <b>Parse.bot: переход на аккаунт {acc['n']}</b>\n"
                                         f"<blockquote>На аккаунте {current} закончились кредиты. "
                                         f"Проверка стока продолжается с аккаунта {acc['n']} из {len(order)}.</blockquote>")
                return acc
        return None


def _credits_exhausted(status: int, body: str) -> bool:
    low = body.lower()
    words = ("credit", "quota", "limit", "balance", "payment", "insufficient", "exhaust")
    if status == 402:
        return True
    if status in (401, 403, 429) and any(w in low for w in words):
        return True
    return status >= 400 and ("credit" in low or "quota" in low)


async def _request_stock(acc: dict):
    headers = {STOCK_API_KEY_HEADER: acc["key"]} if acc["key"] else {}
    snapshot = os.getenv("STOCK_API_SNAPSHOT", "").strip()  # нужен только если в curl-примере API есть API-Snapshot-Version
    if snapshot:
        headers["API-Snapshot-Version"] = snapshot
    for pair in filter(None, (x.strip() for x in os.getenv("STOCK_API_EXTRA_HEADERS", "").split(","))):
        name, _, value = pair.partition(":")  # формат: Имя:значение,Имя2:значение2
        if name.strip() and value.strip():
            headers[name.strip()] = value.strip()
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(acc["url"], headers=headers) as resp:
            body = await resp.text()
            if _credits_exhausted(resp.status, body):
                raise StockCreditsOut()
            if resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status}: {body[:200]}")
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise RuntimeError(f"источник вернул не JSON: {body[:200]}") from exc
    if isinstance(data, dict) and str(data.get("status", "success")).lower() not in ("success", "ok") \
            and any(w in body.lower() for w in ("credit", "quota")):
        raise StockCreditsOut()
    return data


async def fetch_stock_json():
    if not STOCK_ACCOUNTS:
        return None
    for _ in range(len(STOCK_ACCOUNTS)):
        acc = await pick_account()
        if acc is None:
            break
        try:
            data = await _request_stock(acc)
        except StockCreditsOut:
            await set_config(_month_key(f"stock_dead_a{acc['n']}"), 1)
            LOG.warning("stock: на аккаунте %s закончились кредиты", acc["n"])
            continue  # pick_account на следующем круге переключит на другой аккаунт и напишет создателю
        await stock_count_call(acc["n"])
        return data
    raise StockAllExhausted("кредиты закончились на всех аккаунтах Parse.bot")


async def _all_exhausted() -> int:
    warn_key = _month_key("stock_budget_warned")
    if not await get_config(warn_key):
        await set_config(warn_key, 1)
        await dm(CREATOR_ID, f"{e(8)} <b>Автосток остановлен:</b> кредиты закончились на всех аккаунтах Parse.bot "
                             f"({len(STOCK_ACCOUNTS)}). Возобновится в начале следующего месяца. "
                             "Чтобы добавить аккаунт: STOCK_API_URL_N и STOCK_API_KEY_N в Railway Variables.")
    LOG.warning("stock: кредиты закончились на всех аккаунтах")
    return 6 * 3600


# ---------------------------- оформление ----------------------------
async def stock_state(kind: str) -> dict:
    import json
    raw = await get_config(f"stock_{kind}")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def next_update_line(epoch: int) -> str:
    """Строка времени следующего обновления: премиум-эмодзи 🕐, жирным курсивом."""
    return f"<b><i>{tg_emoji(11, fallback='🕚')} Следующее обновление: {datetime.fromtimestamp(epoch, MSK).strftime('%H:%M')} МСК</i></b>"


def stock_footer() -> str:
    """Футер стока: «💬Чат по Blox Fruits | 🕚 стоки 24/7» жирным, ссылки в тексте."""
    chat_icon = '<tg-emoji emoji-id="5443038326535759644">💬</tg-emoji>'
    return (f"<b>{chat_icon}{link('Чат по Blox Fruits', LINKS['chat'])} | "
            f"{tg_emoji(11, fallback='🕚')} {link('стоки 24/7', LINKS['stock'])}</b>")


async def stock_text(kind: str, state: dict, active: bool) -> str:
    icons = await stock_icons()
    names = dict(FRUITS)
    lines = []
    for key, price in sorted(state["items"], key=lambda x: x[1]):
        price_text = f"${price:,}" if price else "—"
        lines.append(f"{custom_emoji_html(icons.get(key), '▪️')} {esc(names.get(key, key))} • {price_text}")
    body = "\n".join(lines)
    head = f"Активен {e(62)}" if active else f"Истёк {e(76)}"
    title = (f"{e(30)} Mirage Stock" if kind == "mirage" else f"{e(74)} Normal Stock") + f" ({esc(state['time'])} МСК)"
    if active:
        hours = STOCK_NEXT_HOURS[kind]
        return (f"{head}\n{title}\n<blockquote>{body}</blockquote>\n\n{stock_footer()}\n\n"
                f"<b><i>{e(11)} Следующее обновление через {hours} часа!</i></b>")
    return f"{head}\n{title}\n<blockquote>{body}</blockquote>\n{stock_footer()}"


async def load_board() -> dict:
    import json
    raw = await get_config("stock_board")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


async def save_board(board: dict) -> None:
    import json
    await set_config("stock_board", json.dumps(board))


def _stock_block(kind: str, state: dict, active: bool, icons: dict, names: dict) -> str:
    lines = []
    for key, price in sorted(state["items"], key=lambda x: x[1]):
        price_text = f"${price:,}" if price else "—"
        lines.append(f"{custom_emoji_html(icons.get(key), '▪️')} {esc(names.get(key, key))} • {price_text}")
    head = f"Активен {e(62)}" if active else f"Истёк {e(76)}"
    title = (f"{e(30)} Mirage Stock" if kind == "mirage" else f"{e(74)} Normal Stock") + f" ({esc(state['time'])} МСК)"
    return f"{head}\n{title}\n<blockquote>" + "\n".join(lines) + "</blockquote>"


async def render_kind(kind: str) -> str | None:
    """Текст одного вида стока (Normal или Mirage): текущий сток, «Активен» или «Истёк»."""
    state = await stock_state(kind)
    if not state.get("items"):
        return None
    now = now_ts()
    active = not (state.get("epoch") and state["epoch"] <= now)
    icons = await fruit_icons()
    block = _stock_block(kind, state, active, icons, dict(FRUITS))
    nxt = stock_expiry(kind, state) if active else None
    next_line = (f"\n\n{next_update_line(nxt)}" if nxt else "")
    text = block + f"\n\n{stock_footer()}" + next_line
    return text


async def render_stock_message() -> str | None:
    return await render_kind("normal") or await render_kind("mirage")


def _fit_caption(text: str, limit: int = 1000) -> str:
    """Подпись к фото в Telegram — не больше 1024 видимых символов."""
    if visible_len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[:cut.rfind("\n")] if "\n" in cut else cut


async def _group_render(kind: str, state: dict, active: bool) -> tuple[bytes | None, str]:
    """Фото и текст сообщения группы для состояния стока (активный или «Истёк»)."""
    from stock_image import compose_stock_image
    icons = await fruit_icons()
    names = dict(FRUITS)
    block = _stock_block(kind, state, active, icons, names)
    nxt = stock_expiry(kind, state) if active else None
    next_line = (f"\n\n{next_update_line(nxt)}" if nxt else "")
    text = block + f"\n\n{stock_footer()}" + next_line
    if visible_len(text) > 1000:  # подпись длинная: убираем футер, но время обновления оставляем последней строкой
        text = block + next_line
    items = [(names.get(k, k), p) for k, p in state["items"]]
    img = await asyncio.to_thread(compose_stock_image, kind, items, active)
    return img, _fit_caption(text)


async def _group_send(chat_id: int, board: dict, kind: str, state: dict, active: bool) -> None:
    """Новое сообщение стока в группе (фото + описание). Если фото не получилось — текст."""
    from aiogram.types import BufferedInputFile
    try:
        img, text = await _group_render(kind, state, active)
    except Exception:
        LOG.exception("stock group %s: картинка не собралась, отправляю текст", kind)
        img, text = None, _fit_caption(_stock_block(kind, state, active, await fruit_icons(), dict(FRUITS)) + f"\n\n{stock_footer()}")
    sent = None
    if img is not None:
        try:
            sent = await B().send_photo(chat_id, BufferedInputFile(img, filename=f"stock_{kind}.png"),
                                        caption=R(text), parse_mode="HTML", message_thread_id=thread(TOPICS["stock"]))
        except Exception:
            LOG.exception("stock group %s: фото не отправилось, отправляю текст", kind)
    if sent is None:
        sent = await B().send_message(chat_id, R(text), message_thread_id=thread(TOPICS["stock"]))
    board[f"{kind}_msg"] = sent.message_id
    await save_board(board)


async def _group_expire(chat_id: int, board: dict, kind: str, state: dict) -> None:
    """Сообщение прошлого стока этого вида меняется на «Истёк»: фон B и подпись."""
    from aiogram.types import BufferedInputFile, InputMediaPhoto
    mid = board.pop(f"{kind}_msg", None)
    if not mid:
        return
    try:
        img, text = await _group_render(kind, state, False)
        await B().edit_message_media(
            InputMediaPhoto(media=BufferedInputFile(img, filename=f"stock_{kind}.png"), caption=R(text), parse_mode="HTML"),
            chat_id=chat_id, message_id=mid, reply_markup=None)
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            LOG.warning("stock group %s: не удалось пометить «Истёк» (%s)", kind, exc)
    await save_board(board)


async def _drop_legacy_board(chat_id: int, board: dict) -> None:
    """Убирает общее сообщение прошлого формата (Normal + Mirage в одном)."""
    if board.get("msg"):
        try:
            await B().delete_message(chat_id, board["msg"])
        except Exception:
            pass
        for k in ("msg", "period", "normal", "mirages"):
            board.pop(k, None)
        await save_board(board)


async def _cleanup_legacy_stock_posts(chat_id: int) -> None:
    """Убирает посты прежних форматов (отдельные сообщения, единое сообщение 3.5.x)."""
    legacy = await get_config("stock_msg")
    if legacy:
        try:
            await B().delete_message(chat_id, int(legacy))
        except Exception:
            pass
        await set_config("stock_msg", "")
    for kind in ("normal", "mirage"):
        st = await stock_state(kind)
        if st.get("msg"):
            try:
                await B().delete_message(chat_id, st["msg"])
            except Exception:
                pass
            st["msg"] = None
            await set_config(f"stock_{kind}", json.dumps(st))


def stock_period(kind: str, state: dict) -> int:
    """Номер 4-часового окна Normal, в которое попадает начало этого стока (сток Mirage — то окно, в которое он начался)."""
    start = state["epoch"] - STOCK_NEXT_HOURS[kind] * 3600 if state.get("epoch") else now_ts()
    return int((start + 600) // (STOCK_NEXT_HOURS["normal"] * 3600))  # +10 минут: допуск на неточное время смены у источника


async def board_update(chat_id: int, kind: str, state: dict, old: dict | None = None) -> None:
    """Каждый новый сток — новое сообщение. Прошлый сток этого вида меняется на «Истёк»."""
    async with lock_for("stock_board"):
        board = await load_board()
        await _drop_legacy_board(chat_id, board)
        if old and old.get("items"):
            try:
                await _group_expire(chat_id, board, kind, old)
            except Exception:
                LOG.exception("stock group %s: прошлый сток не помечен", kind)
        await _cleanup_legacy_stock_posts(chat_id)
        try:
            await _group_send(chat_id, board, kind, state, stock_is_active(state, kind))
        except Exception:
            LOG.exception("stock group %s: новое сообщение не отправлено", kind)  # сток сохранён


async def rebuild_board(chat_id: int) -> int | None:
    """Собирает сообщения стока заново из сохранённых данных (/stockclean)."""
    board: dict = {}
    await save_board(board)
    mid = None
    for kind in ("normal", "mirage"):
        state = await stock_state(kind)
        if state.get("items"):
            await _group_send(chat_id, board, kind, state, stock_is_active(state, kind))
            mid = mid or board.get(f"{kind}_msg")
    return mid


async def refresh_stock_message(chat_id: int | None, resend: bool = False) -> int | None:
    """Помечает сток «Истёк», когда его время вышло (сообщение меняется один раз). resend — отправить заново."""
    if not chat_id:
        return None
    async with lock_for("stock_board"):
        board = await load_board()
        for kind in ("normal", "mirage"):
            state = await stock_state(kind)
            if not state.get("items"):
                continue
            if resend and board.get(f"{kind}_msg"):
                try:
                    await B().delete_message(chat_id, board[f"{kind}_msg"])
                except Exception:
                    pass
                board.pop(f"{kind}_msg", None)
            if not stock_is_active(state, kind) and board.get(f"{kind}_msg"):
                await _group_expire(chat_id, board, kind, state)
            elif stock_is_active(state, kind) and not board.get(f"{kind}_msg"):
                await _group_send(chat_id, board, kind, state, True)
        return board.get("normal_msg") or board.get("mirage_msg")


async def publish_stock(kind: str, items: list, force: bool = False, epoch: int | None = None) -> bool:
    """Обновляет единое сообщение стока: прошлый сток этого вида -> «Истёк 🔴», новый -> «Активен 🟢». False, если сток не изменился."""
    import json
    chat_id = await main_chat()
    if not chat_id:
        return False
    resolved = [[key, price or PRICES.get(key, 0)] for key, price in items]
    keys = sorted(k for k, _ in resolved)
    async with lock_for("stock", kind):
        old = await stock_state(kind)
        if not force:
            if epoch is not None and old.get("epoch") and epoch < old["epoch"]:
                return False  # это более старый сток, чем уже опубликованный
            if epoch is not None and old.get("epoch") is None and old.get("keys") == keys and old.get("items"):
                old["epoch"] = epoch  # тот же сток, опубликованный вручную — не дублируем
                await set_config(f"stock_{kind}", json.dumps(old))
                return False
            if epoch is not None and old.get("epoch") == epoch and old.get("keys") == keys:
                return False  # тот же сток (и время, и фрукты); если фрукты другие — публикуем новый
            if epoch is None and old.get("keys") == keys:
                return False
        if epoch:  # сток начался за период до следующей смены
            started = datetime.fromtimestamp(epoch - STOCK_NEXT_HOURS[kind] * 3600, MSK).strftime("%H:%M")
        else:
            started = datetime.now(MSK).strftime("%H:00")
        prev = {"items": old["items"], "time": old["time"]} if old.get("items") else None
        state = {"keys": keys, "items": resolved, "time": started, "epoch": epoch, "msg": None, "prev": prev}
        await set_config(f"stock_{kind}", json.dumps(state))
        try:
            await board_update(chat_id, kind, state, old)
        except Exception:
            await set_config(f"stock_{kind}", json.dumps(old))  # откат — повторим при следующей проверке
            raise
        old_dms = await take_stock_dms(kind)  # личные уведомления о прошлом стоке
    try:
        await expire_stock_dms(kind, old, old_dms)
    except Exception:
        LOG.exception("stock dm expire failed")
    try:
        await stock_history_record(kind, state)
    except Exception:
        LOG.exception("stock history failed")
    try:
        await notify_stock_subscribers(kind, state)
    except Exception:
        LOG.exception("stock notify failed")
    return True


_stale = 0
_cached: tuple[int, object] | None = None
_stock_status: dict = {"last_check": None, "next_check": None, "error": None}
_err_notice: dict[str, int] = {}


async def stock_tick() -> int:
    """Одна проверка источника. Возвращает, через сколько секунд проверять снова."""
    global _stale, _cached
    now = now_ts()
    if await get_config("stock_paused") == "1":
        return 600  # остановлено командой /stopstock
    if not await main_chat():
        return 60  # чаты ещё не связаны — ничего не тратим, проверим снова через минуту
    if STOCK_ACCOUNTS and await pick_account() is None:
        return await _all_exhausted()  # кредиты кончились на всех аккаунтах
    if _cached and now - _cached[0] < 1200:  # повтор после сбоя публикации — без нового запроса
        data = _cached[1]
    else:
        try:
            data = await fetch_stock_json()
        except StockAllExhausted:
            return await _all_exhausted()
        if data is None:
            return STOCK_POLL_SECONDS
        _cached = (now, data)
    parsed = extract_stock(data)
    resets = extract_resets(data)  # источник может не отдавать время смены — тогда считаем по часам
    stale_clock = False
    stale_src = False
    for kind in ("normal", "mirage"):
        items = parsed.get(kind) or []
        if len(items) < STOCK_MIN_ITEMS:
            if items:
                LOG.warning("stock %s: слишком мало фруктов (%s) — пропускаю", kind, len(items))
            continue
        epoch = resets.get(kind)
        if epoch is not None and epoch <= now:
            # источник отдал сток, у которого время смены уже прошло, — это прошлый сток, не публикуем
            stale_src = True
            LOG.warning("stock %s: источник вернул уже закончившийся сток — пропускаю", kind)
            continue
        if epoch is None:
            period = STOCK_NEXT_HOURS[kind] * 3600
            epoch = (now // period + 1) * period  # ближайшая смена (Normal каждые 4 ч, Mirage каждые 2 ч по UTC)
            old = await stock_state(kind)
            if old.get("keys") == sorted(k for k, _ in items):
                if old.get("epoch") and old["epoch"] <= now:
                    stale_clock = True  # время смены прошло, а список прежний — сайт ещё не обновился
                continue
        if await publish_stock(kind, items, epoch=epoch):
            LOG.info("stock %s опубликован: %s", kind, ", ".join(k for k, _ in items))
    try:  # сток, у которого время смены прошло, помечается «Истёк» в едином сообщении
        await refresh_stock_message(await main_chat())
    except Exception as exc:
        LOG.warning("stock message refresh failed: %s", exc)
    if stale_src and _stale < STOCK_RETRY_TRIES:  # источник ещё не обновился — быстро проверим снова
        _stale += 1
        _cached = None
        return STOCK_RETRY_SECONDS
    anchor = await get_config("stock_anchor")
    if anchor:  # расписание задано командой /startstock: проверки каждые 2 часа от указанной минуты (МСК)
        if stale_clock and _stale < STOCK_RETRY_TRIES:
            _stale += 1
            _cached = None
            return STOCK_RETRY_SECONDS
        _stale = 0
        return max(60, next_anchor_slot(anchor, now) - now)
    economy = STOCK_MONTHLY_LIMIT * max(1, len(STOCK_ACCOUNTS)) < 360 and not STOCK_FULL_MODE
    if resets:
        boundaries = resets
    else:
        if stale_clock and _stale < STOCK_RETRY_TRIES:
            _stale += 1
            _cached = None
            return STOCK_RETRY_SECONDS
        boundaries = {k: (now // (h * 3600) + 1) * (h * 3600) for k, h in STOCK_NEXT_HOURS.items()}
    targets = [boundaries["normal"]] if economy and "normal" in boundaries else list(boundaries.values())
    future = [t for t in targets if t > now]
    if not future:  # источник ещё не обновил данные — повторим чуть позже
        _stale += 1
        _cached = None
        return STOCK_RETRY_SECONDS if _stale <= STOCK_RETRY_TRIES else 1800
    _stale = 0
    return max(120, min(future) - now + STOCK_DELAY_SECONDS)


_stock_wake = asyncio.Event()  # будит цикл, когда меняется расписание (/startstock, /stopstock)


def next_anchor_slot(anchor: str, now: int) -> int:
    """Ближайшее время проверки после now: «anchor» по МСК и далее каждые 2 часа (11:02, 13:02, 15:02 …)."""
    hour, minute = (int(x) for x in anchor.split(":"))
    base = int(datetime.fromtimestamp(now, MSK).replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp())
    return base + ((now - base) // 7200 + 1) * 7200


async def stock_idle_wait() -> int:
    """Сколько ждать до следующей проверки по текущему расписанию (без запроса к источнику)."""
    if await get_config("stock_paused") == "1":
        return 600
    anchor = await get_config("stock_anchor")
    if anchor:
        return max(60, next_anchor_slot(anchor, now_ts()) - now_ts())
    return 60


async def _sleep_or_wake(seconds: int) -> bool:
    """True, если проснулись досрочно из-за смены расписания."""
    try:
        await asyncio.wait_for(_stock_wake.wait(), timeout=max(60, seconds))
    except asyncio.TimeoutError:
        return False
    _stock_wake.clear()
    return True


def next_stock_slot(now: int | None = None) -> int:
    """Секунд до ближайшей плановой проверки: нечётные часы по МСК в :02 (01:02, 03:02, 05:02 … 23:02)."""
    now_dt = datetime.fromtimestamp(now or now_ts(), MSK)
    slot = now_dt.replace(minute=2, second=0, microsecond=0)
    if slot.hour % 2 == 0:
        slot += timedelta(hours=1)
    while slot <= now_dt:
        slot += timedelta(hours=2)
    return max(60, int((slot - now_dt).total_seconds()))


async def _notify_stock_error(text: str) -> None:
    """Сообщает создателю об ошибке автостока. Повторных попыток нет: обновить можно вручную или дождаться плановой проверки."""
    now = now_ts()
    if now - _err_notice.get(text, 0) < 3600:
        return
    _err_notice[text] = now
    nxt = datetime.fromtimestamp(now + next_stock_slot(now), MSK).strftime("%H:%M")
    await dm(CREATOR_ID, f"{e(8)} <b>Автосток: ошибка</b>\n<blockquote>{esc(text)[:600]}</blockquote>\n"
                         f"Повторных попыток не будет. Обновить сейчас: /stocknow (1 кредит). "
                         f"Если не обновите, бот сам проверит в {nxt} МСК.")


STOCK_LOCK_KEY = 7340211  # общий замок автостока на весь Postgres


async def stock_leader() -> None:
    """Автосток работает только в одном экземпляре бота. Второй (например, во время деплоя) ждёт, пока замок освободится."""
    while True:
        try:
            async with pool().acquire() as conn:
                if await conn.fetchval("SELECT pg_try_advisory_lock($1)", STOCK_LOCK_KEY):
                    LOG.info("stock: этот экземпляр ведёт автосток")
                    await stock_loop()
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.exception("stock leader")
        await asyncio.sleep(30)


async def stock_loop() -> None:
    await asyncio.sleep(15)
    LOG.info("Автосток запущен")
    run, wait = True, 60
    while True:
        if run:
            wait = 900
            try:
                wait = await stock_tick()
                _stock_status["error"] = None
            except Exception as exc:
                text = f"{type(exc).__name__}: {exc} ({where_failed(exc)})"
                _stock_status["error"] = text
                LOG.warning("stock tick failed: %s", text)
                await _notify_stock_error(text)
                wait = next_stock_slot()  # без повторов: ручное обновление или плановая проверка (нечётные часы МСК, :02)
            _stock_status["last_check"] = now_ts()
        _stock_status["next_check"] = now_ts() + max(60, wait)
        LOG.info("stock: следующая проверка через %s мин", max(1, wait // 60))
        if await _sleep_or_wake(wait):  # расписание изменили — пересчитываем без запроса к источнику
            wait, run = await stock_idle_wait(), False
        else:
            run = True


# ------------------------------ команды ------------------------------
@dp.message(Command("stock"))
async def stock_cmd(msg: Message):
    """Ручной сток: /stock normal rocket, spin, blade  (запасной вариант, если источник недоступен)."""
    if not await redact_zone(msg):
        return
    parts = (msg.text or "").split(maxsplit=2)
    kind = parts[1].lower() if len(parts) > 1 else ""
    if kind not in STOCK_NEXT_HOURS or len(parts) < 3:
        await reply(msg, "({8})<b>Ошибка</b>\n<blockquote>Формат:\n<i>/stock normal rocket, spin, blade</i>\n"
                         "<i>/stock mirage flame, buddha, dough</i></blockquote>")
        return
    names = [x.strip() for x in re.split(r"[,\n;]+", parts[2]) if x.strip()]
    items, unknown = [], []
    for name in names:
        key = _lookup(name)
        (items if key else unknown).append((key, None) if key else name)
    if unknown or not items:
        await reply(msg, "({8})Не распознал: <b>" + esc(", ".join(unknown) or "пусто") + "</b>\nПишите названия фруктов по-английски.")
        return
    period = STOCK_NEXT_HOURS[kind] * 3600
    await publish_stock(kind, items, force=True, epoch=(now_ts() // period + 1) * period)
    await reply(msg, f"({{20}})Сток {kind} опубликован.")


@dp.message(Command("stockpublish"))
async def stockpublish_cmd(msg: Message):
    """/stockpublish — отправить единое сообщение стока ещё раз. Время, таймер и автопроверка не меняются."""
    if not await redact_zone(msg):
        return
    chat_id = await main_chat()
    if not chat_id:
        await reply(msg, "({8})Основной чат ещё не привязан (/link_hublox).")
        return
    if not await render_stock_message():
        await reply(msg, "({8})Сток ещё не публиковался.")
        return
    states = [await stock_state(k) for k in ("normal", "mirage")]
    if all((st.get("epoch") and st["epoch"] <= now_ts()) for st in states if st.get("items")):
        await reply(msg, "({8})Сохранённый сток уже закончился, повторять нечего. "
                         "Чтобы получить и опубликовать новый, отправьте /stocknow (1 кредит). "
                         "/stockcheck только показывает данные источника и ничего не публикует.")
        return
    await refresh_stock_message(chat_id, resend=True)
    await reply(msg, "({20})Сток отправлен ещё раз одним сообщением. Таймер не менялся.")


@dp.message(Command("startstock"))
async def startstock_cmd(msg: Message):
    """/startstock 11:02 — проверять сток каждые 2 часа от указанного времени по МСК."""
    if not await redact_zone(msg):
        return
    if not STOCK_ACCOUNTS:
        await reply(msg, "({8})Источник не настроен: добавьте STOCK_API_URL и STOCK_API_KEY в Railway Variables.")
        return
    args = command_args(msg)
    m = re.fullmatch(r"([01]?\d|2[0-3])[:.]([0-5]\d)", args[0]) if args else None
    if not m:
        current = await get_config("stock_anchor")
        await reply(msg, "({8})<b>Укажите время по МСК</b>\n<blockquote>Формат: <i>/startstock 11:02</i>\n"
                         "Бот будет проверять сток каждые 2 часа начиная с этой минуты (11:02, 13:02, 15:02 …).\n"
                         "Ставьте время сразу после смены стока, например на 1–2 минуты позже.</blockquote>"
                         + (f"\nСейчас: <b>{esc(current)} МСК</b>" if current else ""))
        return
    anchor = f"{int(m.group(1)):02d}:{m.group(2)}"
    await set_config("stock_anchor", anchor)
    await set_config("stock_paused", "0")
    _stock_wake.set()
    first = next_anchor_slot(anchor, now_ts())
    slots = ", ".join(datetime.fromtimestamp(first + 7200 * i, MSK).strftime("%H:%M") for i in range(4))
    left = max(1, (first - now_ts()) // 60)
    await reply(msg, f"({{20}})<b>Автосток запущен</b>\n<blockquote>Проверки каждые 2 часа по МСК: {slots} …\n"
                     f"Первая проверка через {left} мин.\nNormal обновится на тех проверках, где он реально сменился (каждые 4 часа).</blockquote>")


@dp.message(Command("stopstock"))
async def stopstock_cmd(msg: Message):
    if not await redact_zone(msg):
        return
    await set_config("stock_paused", "1")
    _stock_wake.set()
    await reply(msg, "({20})Автосток остановлен. Запустить снова: <i>/startstock 11:02</i>")


@dp.message(Command("stocknow"))
async def stocknow_cmd(msg: Message):
    """Свежий запрос к источнику (1 кредит): публикует новый сток, а если сток тот же — перевыкладывает текущий активный."""
    global _cached
    if not await redact_zone(msg):
        return
    if not STOCK_ACCOUNTS:
        await reply(msg, "({8})Источник не настроен: добавьте STOCK_API_URL и STOCK_API_KEY в Railway Variables.")
        return
    chat_id = await main_chat()
    if not chat_id:
        await reply(msg, "({8})Основной чат ещё не привязан (/link_hublox).")
        return

    async def snapshot() -> dict:
        out = {}
        for k in ("normal", "mirage"):
            st = await stock_state(k)
            out[k] = (st.get("keys"), st.get("epoch"), st.get("time"))
        return out

    before = await snapshot()
    _cached = None  # не берём кэш: нужен свежий ответ источника
    try:
        wait = await stock_tick()
    except Exception as exc:
        await reply(msg, f"({{14}})Ошибка: <code>{esc(f'{type(exc).__name__}: {exc}')}</code>\n"
                         f"Где: {esc(where_failed(exc))}")
        return
    after = await snapshot()
    changed = [k for k in before if before[k] != after[k]]
    if changed:
        result = f"({{20}})Опубликован новый сток: <b>{esc(', '.join(changed))}</b> (тема «Стоки 24/7»)."
    else:
        active = [k for k in ("normal", "mirage") if stock_is_active(await stock_state(k), k)]
        if active:
            # сток тот же, но в теме могло остаться неверное сообщение — перевыкладываем текущий
            await refresh_stock_message(chat_id, resend=True)
            result = (f"({{20}})Источник отдал тот же сток. Перевыложил текущий активный сток: "
                      f"<b>{esc(', '.join(active))}</b>.")
        else:
            result = ("({8})Новый сток не опубликован: активного стока сейчас нет "
                      "(источник отдал уже закончившийся сток или данные ещё не обновились).")
    await reply(msg, f"{result}\nАвтопроверка снова через {max(1, wait // 60)} мин.")


@dp.message(Command("stockstatus"))
async def stockstatus_cmd(msg: Message):
    """Состояние автостока без запроса к источнику (кредиты не тратит)."""
    if not await redact_zone(msg):
        return
    fmt = lambda ts: datetime.fromtimestamp(ts, MSK).strftime("%d.%m %H:%M МСК") if ts else "—"  # noqa: E731
    anchor = await get_config("stock_anchor")
    paused = await get_config("stock_paused") == "1"
    mode = ("экономный (только смены Normal)" if STOCK_MONTHLY_LIMIT * max(1, len(STOCK_ACCOUNTS)) < 360 and not STOCK_FULL_MODE
            else "полный (каждые 2 часа)")
    lines = [f"Источник: {'настроен' if STOCK_ACCOUNTS else 'НЕ настроен'}",
             f"Цикл запущен: {'да' if _stock_task and not _stock_task.done() else 'нет'}",
             f"Режим: {mode}",
             f"Расписание: {'каждые 2 ч от ' + anchor + ' МСК' if anchor else 'по часам (чётные часы UTC)'}" + (" — ОСТАНОВЛЕНО" if paused else ""),
             f"Последняя проверка: {fmt(_stock_status['last_check'])}",
             f"Следующая проверка: {fmt(_stock_status['next_check'])}",
             f"Аккаунт Parse: №{await stock_current_acc() if STOCK_ACCOUNTS else '—'} (подключено: {len(STOCK_ACCOUNTS)})",
             f"Ошибка: {esc(_stock_status['error'] or 'нет')}"]
    for acc in STOCK_ACCOUNTS:
        dead = " — кредиты кончились" if await get_config(_month_key(f"stock_dead_a{acc['n']}")) else ""
        lines.append(f"Аккаунт {acc['n']}: запросов {await stock_calls_used(acc['n'])}/{STOCK_MONTHLY_LIMIT}{dead}")
    chat_id = await main_chat()
    for kind in ("normal", "mirage"):
        st = await stock_state(kind)
        if st.get("items"):
            nxt = fmt(st["epoch"]) if st.get("epoch") else "—"
            lines.append(f"{kind}: сток {st['time']} МСК, след. смена {nxt}")
        else:
            lines.append(f"{kind}: ещё не публиковался")
    board_now = await load_board()
    for k, label in (("normal", "Normal"), ("mirage", "Mirage")):
        mid = board_now.get(f"{k}_msg")
        if mid and chat_id and msg_url(chat_id, int(mid)):
            lines.append(f"Сообщение {label} стока: {msg_url(chat_id, int(mid))}")
    if not chat_id:
        lines.append("ВНИМАНИЕ: основной чат не привязан (/link_hublox)")
    await reply(msg, "({21})<b>Автосток</b>\n<blockquote>" + "\n".join(esc(x) for x in lines) + "</blockquote>")


async def stockacc_view() -> tuple[str, InlineKeyboardMarkup]:
    """Экран выбора аккаунта Parse.bot: текущий, расход запросов, кнопки переключения."""
    cur = await stock_current_acc()
    lines, buttons = [], []
    for acc in sorted(STOCK_ACCOUNTS, key=lambda a: a["n"]):
        dead = bool(await get_config(_month_key(f"stock_dead_a{acc['n']}")))
        used = await stock_calls_used(acc["n"])
        mark = "✅ " if acc["n"] == cur else ""
        state = " — кредиты кончились" if dead else (" — лимит" if used >= STOCK_MONTHLY_LIMIT else "")
        lines.append(f"{mark}Аккаунт {acc['n']}: запросов {used}/{STOCK_MONTHLY_LIMIT}{state}")
        buttons.append(btn(f"{'● ' if acc['n'] == cur else ''}Аккаунт {acc['n']}", f"sacc_{acc['n']}",
                           style="success" if acc["n"] == cur else None))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("Закрыть", "sacc_close")])
    text = ("({21})<b>Аккаунты Parse.bot</b>\n<blockquote>" + "\n".join(esc(x) for x in lines) + "</blockquote>\n"
            "Нажмите на аккаунт, чтобы переключиться, или <code>/stockacc 2</code>.\n"
            "<i>Если у выбранного аккаунта кончатся кредиты, бот сам перейдёт на следующий.</i>")
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def stockacc_switch(n: int) -> str | None:
    """Переключает аккаунт. Возвращает текст ошибки или None."""
    if not any(a["n"] == n for a in STOCK_ACCOUNTS):
        have = ", ".join(str(a["n"]) for a in sorted(STOCK_ACCOUNTS, key=lambda a: a["n"]))
        return f"Аккаунта {n} нет. Подключены: {have}."
    async with lock_for("stock_acc"):
        await set_config("stock_acc", n)
    return None


@dp.message(Command("stockacc"))
async def stockacc_cmd(msg: Message, command: CommandObject):
    """/stockacc — список аккаунтов Parse.bot; /stockacc N — переключиться на аккаунт N."""
    if not await redact_zone(msg):
        return
    if not STOCK_ACCOUNTS:
        await reply(msg, "({8})Источник не настроен: добавьте STOCK_API_URL и STOCK_API_KEY в Railway Variables.")
        return
    arg = (command.args or "").strip()
    if arg:
        if not arg.isdigit():
            await reply(msg, "({8})Номер аккаунта — число, например <code>/stockacc 2</code>.")
            return
        err = await stockacc_switch(int(arg))
        if err:
            await reply(msg, f"({{8}}){esc(err)}")
            return
    text, markup = await stockacc_view()
    await say(msg, (f"({{20}})Переключено на аккаунт {int(arg)}.\n" if arg else "") + text, markup)


@dp.callback_query(F.data.startswith("sacc_"))
async def stockacc_cb(cb: CallbackQuery):
    if not _creator_only(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    val = cb.data.removeprefix("sacc_")
    if val == "close":
        await cb.message.delete()
        return
    if not val.isdigit():
        await cb.answer()
        return
    err = await stockacc_switch(int(val))
    if err:
        await cb.answer(err, show_alert=True)
        return
    text, markup = await stockacc_view()
    try:
        await edit(cb, text, markup)
    except Exception:
        pass
    await cb.answer(f"Аккаунт {val} включён")


@dp.message(Command("stockcheck"))
async def stockcheck_cmd(msg: Message):
    """Проверка источника: что вернул и как бот это разобрал."""
    if not await redact_zone(msg):
        return
    if not STOCK_ACCOUNTS:
        await reply(msg, "({8})Источник не настроен. Добавьте в Railway Variables <code>STOCK_API_URL</code> "
                         "(и <code>STOCK_API_KEY</code>, если нужен ключ).")
        return
    import json
    try:
        data = await fetch_stock_json()
    except StockAllExhausted:
        await reply(msg, f"({{8}})Кредиты закончились на всех {len(STOCK_ACCOUNTS)} аккаунтах Parse.bot. "
                         "Автосток приостановлен, пока кредиты не появятся.")
        return
    except Exception as exc:
        await reply(msg, f"({{14}})Источник не ответил: <code>{esc(exc)}</code>\nГде: {esc(where_failed(exc))}")
        return
    parsed = extract_stock(data)
    resets = extract_resets(data)
    names = dict(FRUITS)
    lines = [f"{kind}: " + (", ".join(names[k] for k, _ in items) or "—") for kind, items in parsed.items()] or ["ничего не распознано"]
    raw = esc(json.dumps(data, ensure_ascii=False)[:1200])
    for kind, ts in resets.items():
        lines.append(f"{kind}: следующая смена {datetime.fromtimestamp(ts, MSK):%d.%m %H:%M} МСК")
    cur = await stock_current_acc()
    lines.append(f"аккаунт №{cur}: запросов в этом месяце {await stock_calls_used(cur)}/{STOCK_MONTHLY_LIMIT}")
    await reply(msg, "({39})<b>Проверка источника</b>\n<blockquote>" + "\n".join(esc(x) for x in lines) +
                     f"</blockquote>\n<b>Сырой ответ (начало):</b>\n<pre>{raw}</pre>")


# ------------------- подписки на фрукты (кнопка «Сток») -------------------
async def notify_stock_subscribers(kind: str, state: dict) -> None:
    """Личное уведомление тем, кто отметил фрукт, который появился в стоке."""
    rows = await pool().fetch("SELECT DISTINCT user_id FROM stock_subs WHERE fruit = ANY($1::text[])", state["keys"])
    if not rows:
        return
    body = await stock_text(kind, state, True)
    sent_ids: dict[str, int] = {}
    for r in rows:
        uid = r["user_id"]
        known = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
        who = mention(uid, known and known["username"], known and known["full_name"])
        try:
            sent = await B().send_message(uid, R(f"{who} фрукт в стоке!\n{body}"))
            sent_ids[str(uid)] = sent.message_id
        except Exception:
            pass
        await asyncio.sleep(0.05)  # не упираемся в лимиты Telegram
    await set_config(f"stock_dm_{kind}", json.dumps(sent_ids))  # чтобы потом пометить сток как истёкший


async def take_stock_dms(kind: str) -> dict[str, int]:
    """Забирает (и стирает) список личных уведомлений о прошлом стоке этого типа."""
    raw = await get_config(f"stock_dm_{kind}")
    if not raw:
        return {}
    await set_config(f"stock_dm_{kind}", "")
    try:
        return json.loads(raw)
    except ValueError:
        return {}


async def expire_stock_dms(kind: str, old: dict, sent: dict[str, int]) -> None:
    """Личные уведомления о стоке, который истёк: «Истёк 🔴», как в группе."""
    if not sent or not old.get("items"):
        return
    body = await stock_text(kind, old, False)
    for uid, message_id in sent.items():
        known = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", int(uid))
        who = mention(int(uid), known and known["username"], known and known["full_name"])
        try:
            await B().edit_message_text(R(f"{who} этот сток больше не активен.\n{body}"),
                                        chat_id=int(uid), message_id=message_id)
        except Exception as exc:
            if "not modified" not in str(exc).lower():
                LOG.debug("expire stock dm failed: %s", exc)
        await asyncio.sleep(0.05)


STOCK_MENU_TEXT = (f"{e(74)} <b>Сток</b>\n<blockquote>Отметьте фрукты. Когда любой из них появится в Normal "
                   "или Mirage стоке, бот пришлёт уведомление сюда, в личные сообщения.</blockquote>")


STOCK_HISTORY_MAX = 20


def stock_expiry(kind: str, state: dict) -> int | None:
    """Когда сток заканчивается. Если epoch не сохранён (ручная публикация), считаем по времени начала и периоду."""
    if state.get("epoch"):
        return state["epoch"]
    try:
        hh, mm = (int(x) for x in str(state.get("time", "")).split(":"))
    except ValueError:
        return None
    now = datetime.now(MSK)
    started = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if started > now:
        started -= timedelta(days=1)
    return int(started.timestamp()) + STOCK_NEXT_HOURS[kind] * 3600


def stock_is_active(state: dict, kind: str = "normal") -> bool:
    if not state.get("items"):
        return False
    ep = stock_expiry(kind, state)
    return True if not ep else now_ts() < ep  # после времени окончания — «Истёк»


def where_failed(exc: BaseException) -> str:
    """Где в app.py произошла ошибка: функция и строка (для отчёта в /stockcheck, /stocknow, /stockstatus)."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename.endswith("app.py")]
    if not frames:
        return "вне основного кода бота"
    f = frames[-1]
    return f"функция {f.name}, строка {f.lineno}"


def stock_kind_title(kind: str) -> str:
    return "Mirage Stock" if kind == "mirage" else "Normal Stock"


def _kind_of(value: str) -> str:
    return "mirage" if value == "mirage" else "normal"


async def stock_panel(kind: str) -> tuple[bytes | None, str]:
    """Картинка и подпись для вида стока (Normal / Mirage)."""
    from stock_image import compose_stock_image
    state = await stock_state(kind)
    if not state.get("items"):
        return None, f"{e(74)} <b>{stock_kind_title(kind)}</b>\n<blockquote>Сток пока не опубликован.</blockquote>"
    active = stock_is_active(state, kind)
    names = dict(FRUITS)
    items = [(names.get(k, k), p) for k, p in state["items"]]
    img = await asyncio.to_thread(compose_stock_image, kind, items, active)
    return img, await stock_text(kind, state, active)


def stock_view_markup(kind: str) -> InlineKeyboardMarkup:
    if kind == "normal":
        switch = btn("Mirage Stock", "sv_mirage", icon_id="5325547803936572038")
    else:
        switch = btn("Normal Stock", "sv_normal", icon_id="5278702045883292456")  # без цвета: Telegram не даёт прозрачный
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("Обновить", f"sv_refresh_{kind}", icon_id="5375338737028841420", style="success"),
         btn("Уведомления", f"sv_notify_{kind}", icon_id="5458603043203327669", style="success")],
        [switch],
        [btn("История стока", f"sv_hist_{kind}", icon_id="5231200819986047254"), BACK()],
    ])


async def stock_send(message: Message, kind: str) -> None:
    from aiogram.types import BufferedInputFile
    img, text = await stock_panel(kind)
    markup = stock_view_markup(kind)
    if img is None:
        await message.answer(R(text), reply_markup=markup)
        return
    await message.answer_photo(BufferedInputFile(img, filename=f"stock_{kind}.png"), caption=R(text),
                               parse_mode="HTML", reply_markup=markup)


async def stock_show(cb: CallbackQuery, kind: str) -> None:
    """Переключает Normal / Mirage в том же сообщении (меняется фото и подпись)."""
    from aiogram.types import BufferedInputFile, InputMediaPhoto
    msg = cb.message
    img, text = await stock_panel(kind)
    markup = stock_view_markup(kind)
    if img is not None and msg.photo:
        try:
            await msg.edit_media(InputMediaPhoto(media=BufferedInputFile(img, filename=f"stock_{kind}.png"),
                                                 caption=R(text), parse_mode="HTML"), reply_markup=markup)
            await cb.answer()
            return
        except Exception as exc:
            if "not modified" in str(exc).lower():
                await cb.answer()
                return
            LOG.warning("stock view edit failed: %s", exc)
    try:
        await msg.delete()
    except Exception:
        pass
    await stock_send(msg, kind)
    await cb.answer()


async def stock_history_record(kind: str, state: dict) -> None:
    started = int(state["epoch"] - STOCK_NEXT_HOURS[kind] * 3600) if state.get("epoch") else now_ts()
    for key in state.get("keys", []):
        await pool().execute("INSERT INTO stock_history (kind, fruit, seen_at) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
                             kind, key, started)
        # храним только 20 последних появлений фрукта, чтобы база не разрасталась
        await pool().execute(
            "DELETE FROM stock_history WHERE fruit=$1 AND (kind, seen_at) NOT IN "
            "(SELECT kind, seen_at FROM stock_history WHERE fruit=$1 ORDER BY seen_at DESC LIMIT $2)",
            key, STOCK_HISTORY_MAX)


async def stock_menu_markup(user_id: int, back: str = "sv_normal") -> InlineKeyboardMarkup:
    icons = await stock_icons()
    chosen = {r["fruit"] for r in await pool().fetch("SELECT fruit FROM stock_subs WHERE user_id=$1", user_id)}
    buttons = [btn(name, f"ssub_{key}", icon_id=icons.get(key), style="success" if key in chosen else None)
               for key, name in FRUITS]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("({14}) Очистить выбор", "stock_clear")])
    rows.append([btn("Назад", back)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _back_from(cb: CallbackQuery) -> str:
    """Куда ведёт «Назад» на экране уведомлений (запоминаем из кнопки, чтобы не сбросить при выборе фрукта)."""
    markup = cb.message.reply_markup if cb.message else None
    for row in (markup.inline_keyboard if markup else []):
        for b in row:
            if b.callback_data in ("sv_normal", "sv_mirage"):
                return b.callback_data
    return "sv_normal"


@dp.callback_query(F.data == "menu_stock")
async def menu_stock(cb: CallbackQuery):
    await stock_show(cb, "normal")


@dp.callback_query(F.data.in_({"sv_normal", "sv_mirage"}))
async def stock_switch(cb: CallbackQuery):
    await stock_show(cb, _kind_of(cb.data.removeprefix("sv_")))


@dp.callback_query(F.data.startswith("sv_refresh_"))
async def stock_refresh(cb: CallbackQuery):
    await stock_show(cb, _kind_of(cb.data.removeprefix("sv_refresh_")))


@dp.callback_query(F.data.startswith("sv_notify_"))
async def stock_notify_screen(cb: CallbackQuery):
    kind = _kind_of(cb.data.removeprefix("sv_notify_"))
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.message.answer(R(STOCK_MENU_TEXT), reply_markup=await stock_menu_markup(cb.from_user.id, back=f"sv_{kind}"))
    await cb.answer()


@dp.callback_query(F.data.startswith("ssub_"))
async def stock_toggle(cb: CallbackQuery):
    key = cb.data.removeprefix("ssub_")
    names = dict(FRUITS)
    if key not in names:
        await cb.answer("Неизвестный фрукт", show_alert=True)
        return
    uid = cb.from_user.id
    res = await pool().execute("DELETE FROM stock_subs WHERE user_id=$1 AND fruit=$2", uid, key)
    if res.endswith(" 0"):
        await pool().execute("INSERT INTO stock_subs (user_id, fruit) VALUES ($1,$2) ON CONFLICT DO NOTHING", uid, key)
        toast = f"{names[key]}: уведомления включены"
    else:
        toast = f"{names[key]}: уведомления выключены"
    try:
        await cb.message.edit_reply_markup(reply_markup=await stock_menu_markup(uid, back=_back_from(cb)))
    except Exception:
        pass
    await cb.answer(toast)


@dp.callback_query(F.data == "stock_clear")
async def stock_clear(cb: CallbackQuery):
    await pool().execute("DELETE FROM stock_subs WHERE user_id=$1", cb.from_user.id)
    try:
        await cb.message.edit_reply_markup(reply_markup=await stock_menu_markup(cb.from_user.id, back=_back_from(cb)))
    except Exception:
        pass
    await cb.answer("Выбор очищен")


def stock_hist_grid(kind: str, icons: dict | None = None) -> InlineKeyboardMarkup:
    """Список фруктов для истории: кнопка фрукта → когда появлялся в этом месяце."""
    icons = icons or DEFAULT_FRUIT_EMOJI
    buttons = [btn(name, f"shk_{kind}_{key}", icon_id=icons.get(key)) for key, name in FRUITS]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn("Назад", f"sv_{kind}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def stock_history_text(key: str) -> str:
    name = dict(FRUITS).get(key, key)
    now = datetime.now(MSK)
    month_start = datetime(now.year, now.month, 1, tzinfo=MSK)
    head = f"<b>{esc(name)}</b>, история за {now:%m.%Y}"
    rows = await pool().fetch("SELECT kind, seen_at FROM stock_history WHERE fruit=$1 AND seen_at>=$2 "
                              "ORDER BY seen_at DESC LIMIT $3", key, int(month_start.timestamp()), STOCK_HISTORY_MAX)
    if rows:
        lines = [f"{datetime.fromtimestamp(r['seen_at'], MSK):%d.%m %H:%M} • {stock_kind_title(r['kind'])}"
                 for r in rows]
        return f"{head}\n<blockquote>" + "\n".join(lines) + "</blockquote>"
    last = await pool().fetchrow("SELECT kind, seen_at FROM stock_history WHERE fruit=$1 "
                                 "ORDER BY seen_at DESC LIMIT 1", key)
    if last:
        when = datetime.fromtimestamp(last["seen_at"], MSK).strftime("%d.%m.%Y")
        return (f"{head}\n<blockquote>В этом месяце не появлялся. Последний раз: <b>{when}</b> "
                f"• {stock_kind_title(last['kind'])}</blockquote>")
    return f"{head}\n<blockquote>Пока нет записей о появлении этого фрукта.</blockquote>"


@dp.callback_query(F.data.startswith("sv_hist_"))
async def stock_history_list(cb: CallbackQuery):
    kind = _kind_of(cb.data.removeprefix("sv_hist_"))
    try:
        await cb.message.delete()
    except Exception:
        pass
    await cb.message.answer(R("({77})<b>История стока</b>\n<blockquote>Выберите фрукт: покажу, когда он появлялся "
                              "в этом месяце (Normal или Mirage). Если в этом месяце не было, покажу дату последнего появления.</blockquote>"),
                            reply_markup=stock_hist_grid(kind, await stock_icons()))
    await cb.answer()


@dp.callback_query(F.data.startswith("shk_"))
async def stock_history_fruit(cb: CallbackQuery):
    _, kind, key = cb.data.split("_", 2)
    text = await stock_history_text(key)
    await edit(cb, text, kb([btn("Назад", f"sv_hist_{_kind_of(kind)}")]))


# ===================== АВТОВАРН (ссылки, спам) =====================
async def auto_warn(msg: Message, reason: str) -> None:
    """Варн от имени бота. Кнопки апелляции у автоварна нет, главные админы его не снимают."""
    user = msg.from_user
    bot_id = B().id
    new, numbers, ban_no, error = await give_warns(msg.chat.id, user.id, 1, reason, bot_id, msg.message_id)
    if not numbers:
        return
    m = mention(user.id, user.username, user.full_name)
    await reply(msg, warn_text(m, new, reason, numbers, None, True))
    await log_action(f"Автоварн {new}/{MAX_WARNS}", bot_id, user.id, user.username, user.full_name,
                     reason, ", ".join(numbers), msg.chat.id, msg.message_id)
    if ban_no:
        await log_action("Бан (лимит варнов 4/4)", bot_id, user.id, user.username, user.full_name,
                         "3.3 Достигнут лимит варнов (4/4)", ban_no, msg.chat.id, msg.message_id)
        await say(msg, ban_text(m, "3.3 Достигнут лимит варнов (4/4)", ban_no, None), appeal_markup([("ban", ban_no)]))


SPAM_MSGS = 5        # больше 4 сообщений
SPAM_WINDOW = 5.0    # за 5 секунд
SPAM_TYPES = {"text", "sticker", "animation", "voice", "video_note", "audio",
              "document", "dice", "poll", "contact", "location", "venue"}  # фото и видео не считаются  # служебные сообщения не считаются
_spam_hist: dict[tuple, deque] = {}
_spam_group: dict[tuple, str] = {}


async def spam_check(msg: Message) -> None:
    user = msg.from_user
    if not user or user.is_bot or msg.sender_chat or msg.chat.type not in ("group", "supergroup"):
        return
    if str(getattr(msg.content_type, "value", msg.content_type)) not in SPAM_TYPES:
        return
    key = (msg.chat.id, user.id)
    if msg.media_group_id:  # альбом из нескольких фото — это одно сообщение
        if _spam_group.get(key) == msg.media_group_id:
            return
        _spam_group[key] = msg.media_group_id
    now = _time.monotonic()
    hist = _spam_hist.setdefault(key, deque(maxlen=SPAM_MSGS))
    hist.append(now)
    if len(_spam_hist) > 5000:
        for k in [k for k, v in _spam_hist.items() if not v or now - v[-1] > 10]:
            _spam_hist.pop(k, None)
            _spam_group.pop(k, None)
    if len(hist) < SPAM_MSGS or now - hist[0] > SPAM_WINDOW:
        return
    hist.clear()
    if msg.chat.id != await main_chat():
        return
    if user.id == CREATOR_ID:  # создатель неприкосновенен; админы и главные админы проверяются как все
        return
    if await rank_of(user.id) == 0:
        row = await user_row(user.id)
        if not (row and row["verified"]):
            return
    if await is_banned(user.id):
        return
    await auto_warn(msg, "3.2 Спам")


class SpamMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        try:
            if isinstance(event, Message):
                await spam_check(event)
        except Exception:
            LOG.exception("spam check failed")
        return await handler(event, data)


# ===================== /off и автозавершение заявок =====================
APP_TTL_HOURS = 24


async def close_application(app_id: int) -> bool:
    res = await pool().execute("UPDATE applications SET status='closed' WHERE id=$1 AND status<>'closed'", app_id)
    if res.endswith(" 0"):
        return False
    await refresh_application_post(app_id)
    spawn(game_on_app_closed(app_id))  # мини-игры: помощникам — счётчики и шанс дропа
    return True


@dp.message(Command("off"))
async def off_cmd(msg: Message):
    """/off #-00045 — создатель завершает заявку; владельцу приходит сообщение в ЛС."""
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return
    args = command_args(msg)
    m = re.fullmatch(r"#?-?(\d{1,9})", args[0]) if args else None
    if not m:
        await reply(msg, "({8})<b>Ошибка завершения заявки</b>\n<blockquote>Укажите номер заявки:\n<i>/off #-00045</i></blockquote>")
        return
    app_id = int(m.group(1))
    app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
    if not app:
        await reply(msg, f"({{8}})Заявка {num(app_id)} не найдена.")
        return
    if app["status"] == "closed":
        await reply(msg, f"({{8}})Заявка {num(app_id)} уже завершена.")
        return
    await close_application(app_id)
    sent = await dm(app["user_id"], f"{e(20)} Ваша заявка <b>{num(app_id)}</b> была завершена @{esc(CREATOR_USERNAME)}")
    await reply(msg, f"({{20}})Заявка {num(app_id)} завершена." +
                ("" if sent else "\nВладельцу не удалось отправить сообщение (он не запускал бота)."))


async def applications_expiry_loop() -> None:
    """Заявка завершается сама через 24 часа после создания."""
    await asyncio.sleep(30)
    while True:
        try:
            rows = await pool().fetch(
                "UPDATE applications SET status='closed' WHERE status<>'closed' AND created_at<$1 RETURNING id",
                now_ts() - APP_TTL_HOURS * 3600)
            for r in rows:
                await refresh_application_post(r["id"])
                spawn(game_on_app_closed(r["id"]))
                await asyncio.sleep(0.3)
        except Exception:
            LOG.exception("applications expiry failed")
        await asyncio.sleep(300)


# ============================= /adminpanel =============================
async def person_html(uid: int) -> str:
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
    return mention(uid, k and k["username"], k and k["full_name"])


async def panel_list():
    rows = await pool().fetch(
        """SELECT m.user_id, m.username, m.level, m.role, k.full_name FROM moderators m
           LEFT JOIN known_users k ON k.user_id = m.user_id
           WHERE m.level>0 AND m.user_id<>$1 ORDER BY m.level DESC, m.user_id""", CREATOR_ID)
    uniques = await pool().fetch(
        """SELECT u.user_id, u.username, u.role, k.full_name FROM unique_roles u
           LEFT JOIN known_users k ON k.user_id = u.user_id ORDER BY u.created_at""")
    buttons, seen = [], {CREATOR_ID}

    def label(r, role):
        name = r["full_name"] or (f"@{r['username']}" if r["username"] else str(r["user_id"]))
        return f"{name} — {role}"[:60]

    for r in rows:
        seen.add(r["user_id"])
        rank = rank_from_level(int(r["level"]))
        buttons.append([btn(label(r, r["role"] or RANK_NAMES[rank]), f"ap_u_{r['user_id']}",
                            icon_id=PREMIUM_EMOJI[30 if rank == 2 else 28])])
    for r in uniques:  # люди с уникальными ролями — тоже в списке
        if r["user_id"] in seen:
            continue
        seen.add(r["user_id"])
        buttons.append([btn(label(r, r["role"] or "Уникальная роль"), f"ap_u_{r['user_id']}", icon_id=PREMIUM_EMOJI[75])])
    buttons.append([btn("({14}) Закрыть", "ap_close")])
    text = (f"{e(21)} <b>Админ-панель</b>\n<blockquote>Выберите человека: админы, главные админы и уникальные роли.</blockquote>"
            if len(buttons) > 1 else f"{e(21)} <b>Админ-панель</b>\nСписок пуст.")
    return text, InlineKeyboardMarkup(inline_keyboard=buttons)


def panel_creator(cb: CallbackQuery) -> bool:
    return cb.from_user.id == CREATOR_ID


@dp.message(Command("adminpanel"))
async def adminpanel_cmd(msg: Message):
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        await reply(msg, "({15})У вас недостаточно прав")
        return
    if msg.chat.id != await admin_chat():
        await reply(msg, "({8})Админ-панель работает только в чате администрации.")
        return
    text, markup = await panel_list()
    # панель — в той теме админ-чата, где написана команда; из общей темы — в тему «Чат админов»
    tid = topic_of(msg) or thread(TOPICS["mod_chat"])
    await B().send_message(msg.chat.id, R(text), reply_markup=markup, message_thread_id=tid)


@dp.callback_query(F.data == "ap_close")
async def ap_close(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await _delete_quiet(cb.message)
    await cb.answer()


@dp.callback_query(F.data == "ap_list")
async def ap_list(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    text, markup = await panel_list()
    await edit(cb, text, markup)


@dp.callback_query(F.data.startswith("ap_u_"))
async def ap_user(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    uid = int(cb.data.removeprefix("ap_u_"))
    markup = kb([btn("({21}) Telegram разрешения", f"ap_tg_{uid}")],
                [btn("({40}) DuoSup разрешения", f"ap_ds_{uid}")],
                [btn("({63}) Назад", "ap_list")])
    await edit(cb, f"{e(21)} <b>Админ:</b> {await person_html(uid)}\n<blockquote>Выберите раздел разрешений.</blockquote>", markup)


async def tg_rights_view(uid: int):
    rights = await get_rights(uid)
    rows = []
    for key, title, emoji_n, _ in PERM_RIGHTS:
        mark = "" if rights.get(key) else "❌ "
        rows.append([btn(f"({{{emoji_n}}}) {mark}{title}", f"ap_tgt_{uid}_{key}", style="success" if rights.get(key) else None)])
    rows.append([btn("({63}) Назад", f"ap_u_{uid}")])
    text = (f"{e(21)} <b>Telegram разрешения</b>\n{await person_html(uid)}\n"
            "<blockquote>Нажмите на право, чтобы включить или выключить. "
            "Изменения сразу применяются во всех чатах.</blockquote>")
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.startswith("ap_tg_"))
async def ap_tg(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    text, markup = await tg_rights_view(int(cb.data.removeprefix("ap_tg_")))
    await edit(cb, text, markup)


@dp.callback_query(F.data.startswith("ap_tgt_"))
async def ap_tg_toggle(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, uid_s, key = cb.data.split("_", 3)
    uid = int(uid_s)
    if key not in {k for k, *_ in PERM_RIGHTS}:
        await cb.answer("Неизвестное право", show_alert=True)
        return
    rights = await get_rights(uid)
    rights[key] = not rights.get(key)
    role = (await pool().fetchval("SELECT role FROM admin_rights WHERE user_id=$1", uid)
            or await pool().fetchval("SELECT role FROM moderators WHERE user_id=$1", uid)
            or await pool().fetchval("SELECT role FROM unique_roles WHERE user_id=$1", uid) or "Админ")
    await pool().execute(
        """INSERT INTO admin_rights (user_id, role, rights, updated_at) VALUES ($1,$2,$3::jsonb,$4)
           ON CONFLICT (user_id) DO UPDATE SET rights=$3::jsonb, updated_at=$4""",
        uid, role, json.dumps(rights), now_ts())
    results = []
    for chat_id in await target_chats():
        if await is_member(chat_id, uid):
            results.append(await promote_in(chat_id, uid, rights, role))
    toast = ("Применено во всех чатах" if results and all(results)
             else "Не удалось обновить права в части чатов" if results else "Сохранено (админа нет в чатах)")
    text, markup = await tg_rights_view(uid)
    await edit(cb, text, markup)
    await cb.answer(toast)


async def ds_view(uid: int):
    override = await cmd_overrides(uid)
    rows = []
    for key, title, min_rank in CMD_PERMS:
        allowed = override.get(key, await perm_default(uid, key, min_rank))
        rows.append([btn(f"({{{20 if allowed else 14}}}) {title}", f"ap_dst_{uid}_{key}")])
    rows.append([btn("({63}) Назад", f"ap_u_{uid}")])
    text = (f"{e(21)} <b>DuoSup разрешения</b>\n{await person_html(uid)}\n"
            "<blockquote>✅ — разрешено, ❌ — запрещено. Нажмите, чтобы переключить.\n"
            "Апелляции, репорты и вопросы по умолчанию выключены.</blockquote>")
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.startswith("ap_ds_"))
async def ap_ds(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    text, markup = await ds_view(int(cb.data.removeprefix("ap_ds_")))
    await edit(cb, text, markup)


@dp.callback_query(F.data.startswith("ap_dst_"))
async def ap_ds_toggle(cb: CallbackQuery):
    if not panel_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, uid_s, key = cb.data.split("_", 3)
    uid = int(uid_s)
    spec = next((x for x in CMD_PERMS if x[0] == key), None)
    if not spec:
        await cb.answer("Неизвестная команда", show_alert=True)
        return
    override = await cmd_overrides(uid)
    default = await perm_default(uid, key, spec[2])
    now_allowed = override.get(key, default)
    new = not now_allowed
    if new == default:
        override.pop(key, None)
    else:
        override[key] = new
    await set_config(f"cmdperm_{uid}", json.dumps(override) if override else "")
    text, markup = await ds_view(uid)
    await edit(cb, text, markup)
    await cb.answer(f"{spec[1]}: {'разрешено' if new else 'запрещено'}")


# ================================== ВИКИ ==================================
WIKI_CATEGORIES = ["Фрукт", "Аксессуар", "Предмет", "Меч", "Оружие", "Боевой стиль", "NPC", "Босс", "Остров", "Событие", "Другое"]
WIKI_SECTIONS = [("description", "Описание"), ("obtain", "Как получить"), ("stats", "Характеристика"), ("notes", "Примечания")]
SKILL_LABELS = ["Клики M1", "Z", "X", "C", "V", "F"]
WIKI_COOLDOWN = 10  # секунд между автоответами вики одному человеку
WIKI_MAX_MEDIA = 10
WIKI_MAX_SKILLS = 30
WIKI_SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wiki_seed.json")
_wiki_index: dict = {"at": 0, "keys": {}, "on": False}
_wiki_last: dict[int, int] = {}


class WikiSt(StatesGroup):
    title = State()
    category = State()
    aliases = State()
    obtain = State()
    description = State()
    photos = State()
    edit_value = State()
    edit_photos = State()
    import_file = State()
    stats = State()
    notes = State()
    sk_form = State()
    sk_label = State()
    sk_text = State()
    sk_media = State()


def wiki_norm(text: str) -> str:
    t = (text or "").lower().replace("ё", "е")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t)).strip()


def wiki_dirty() -> None:
    _wiki_index["at"] = 0


async def wiki_index() -> dict:
    """Режим вики и словарь «название/псевдоним -> id записи» (кэш на 20 секунд)."""
    now = now_ts()
    if now - _wiki_index["at"] > 20:
        keys: dict[str, int] = {}
        for r in await pool().fetch("SELECT id, title, aliases FROM wiki_entries ORDER BY id"):
            try:
                names = [r["title"], *json.loads(r["aliases"] or "[]")]
            except ValueError:
                names = [r["title"]]
            for name in names:
                n = wiki_norm(name)
                if n:
                    keys.setdefault(n, r["id"])
        _wiki_index.update(at=now, keys=keys, on=(await get_config("wiki_on")) == "1")
    return _wiki_index


def wiki_split_aliases(text: str) -> list[str]:
    return [a.strip() for a in re.split(r"[,\n;]", text or "") if a.strip()][:20]


def wiki_text_html(raw: str, keys: dict) -> str:
    """[[Название]] и [[Название|подпись]] превращаются в ссылку: она открывает ЛС бота, и бот рассказывает об этом предмете."""
    def repl(m):
        target, _, label = m.group(1).partition("|")
        label = label or target
        eid = keys.get(wiki_norm(target))
        return f'<a href="https://t.me/{BOT_USERNAME}?start=w_{eid}">{label}</a>' if eid else label
    return re.sub(r"\[\[([^\[\]]{1,80})\]\]", repl, raw or "")


def wiki_rich_html(raw: str, keys: dict) -> str:
    """Текст, скопированный как есть (Premium Emoji, цитаты, ссылки), -> блоки Rich HTML.
    Строки идут абзацами, цитата — blockquote (многострочная — по абзацу на строку), сворачиваемая цитата — раскрывающийся блок."""
    raw = wiki_text_html(raw, keys)
    blocks, buf, stack = [], [], []
    for line in raw.split("\n"):
        for m in _TAG_RE.finditer(line):
            if m.group(0).endswith("/>"):
                continue
            name = m.group(2).lower()
            if m.group(1):
                if name in stack:
                    del stack[len(stack) - 1 - stack[::-1].index(name)]
            else:
                stack.append(name)
        buf.append(line)
        if not stack:
            blocks.append("\n".join(buf))
            buf = []
    if buf:
        blocks.append("\n".join(buf))
    out = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        q = re.match(r"<blockquote([^>]*)>(.*)</blockquote>\s*$", block, re.S)
        if q:
            inner = "".join(f"<p>{ln}</p>" for ln in q.group(2).split("\n") if ln.strip())
            out.append(f"<details><summary>Подробнее</summary>{inner}</details>" if "expandable" in q.group(1)
                       else f"<blockquote>{inner}</blockquote>")
        elif block.startswith("<pre"):
            out.append(block)
        else:
            out.append("<p>" + block.replace("\n", " ") + "</p>")
    return "".join(out)


def wiki_media_of(entry) -> list[tuple[str, str]]:
    items = [("photo", fid) for fid in json.loads(entry["photos"] or "[]")]
    items += [(m.get("t", "video"), m["id"]) for m in json.loads(entry["videos"] or "[]")
              if isinstance(m, dict) and m.get("id")]
    return items[:WIKI_MAX_MEDIA]


def wiki_split_media(items: list) -> tuple[list, list]:
    return ([i for t, i in items if t == "photo"],
            [{"t": t, "id": i} for t, i in items if t != "photo"])


def wiki_media_html(items: list, prefix: str, caption: str) -> tuple[str, dict]:
    """Фото и видео -> слайдшоу (листается в сторону); одно вложение — обычный блок с подписью."""
    if not items:
        return "", {}
    media, tags = {}, []
    for i, (t, fid) in enumerate(items):
        key = f"{prefix}{i}"
        media[key] = (t, fid)
        tags.append(f'<img src="tg://photo?id={key}"/>' if t == "photo" else f'<video src="tg://video?id={key}"/>')
    tag = "tg-slideshow" if len(items) > 1 else "figure"
    return f"<{tag}>{''.join(tags)}<figcaption>{esc(caption)}</figcaption></{tag}>", media


async def wiki_rich_payload(entry) -> tuple[str, dict]:
    """Карточка: название, фото/видео слайдшоу, затем описание, как получить, характеристика, примечания."""
    keys = (await wiki_index())["keys"]
    parts = [f"<h2>{esc(entry['title'])}</h2>", f"<p><i>{esc(entry['category'])}</i></p>"]
    media_html, media = wiki_media_html(wiki_media_of(entry), "m", entry["title"])
    parts.append(media_html)
    filled = False
    for field, title in WIKI_SECTIONS:
        if (entry[field] or "").strip():
            parts.append(f"<h3>{title}</h3>" + wiki_rich_html(entry[field], keys))
            filled = True
    if not filled:
        parts.append("<p><i>Информация пока не добавлена.</i></p>")
    return "".join(parts), media


SKILL_ORDER = ["M1", "Z", "X", "C", "V", "F"]
_LOOKALIKE = str.maketrans({"М": "M", "С": "C", "Х": "X", "Ф": "F"})


def skill_rank(label: str) -> int:
    t = (label or "").strip().upper().translate(_LOOKALIKE)
    if t.startswith("КЛИК") or t.startswith("M1") or t.startswith("M 1"):
        return 0
    for i, k in enumerate(SKILL_ORDER[1:], 1):
        if t[:1] == k and (len(t) == 1 or not t[1].isalnum()):
            return i
    return 50


def wiki_skill_pages(entry, form: int) -> list:
    pages = [sk for sk in json.loads(entry["skills"] or "[]") if int(sk.get("form", 1)) == form]
    return sorted(pages, key=lambda sk: skill_rank(sk.get("label", "")))  # порядок M1, Z, X, C, V, F; остальное — как добавили


def wiki_forms(entry) -> list:
    return sorted({int(sk.get("form", 1)) for sk in json.loads(entry["skills"] or "[]")})


async def wiki_skill_payload(entry, form: int) -> tuple[str, dict]:
    """Одно Rich-сообщение: у каждого приёма заголовок, несколько фото/видео и описание (характеристика, урон)."""
    keys = (await wiki_index())["keys"]
    pages = wiki_skill_pages(entry, form)
    parts, media = [f"<h2>{esc(entry['title'])} — скиллы{' (V2)' if form == 2 else ''}</h2>"], {}
    for i, sk in enumerate(pages):
        parts.append(f"<h3>{esc(sk['label'])}</h3>")
        items = [(m.get("t", "video"), m["id"]) for m in sk.get("media", []) if isinstance(m, dict) and m.get("id")]
        media_html, m = wiki_media_html(items[:WIKI_MAX_MEDIA], f"s{i}_", sk["label"])
        parts.append(media_html)
        media.update(m)
        if (sk.get("text") or "").strip():
            parts.append(wiki_rich_html(sk["text"], keys))
    return "".join(parts), media


async def wiki_plain_html(entry) -> str:
    """Запасной вариант (обычное сообщение), если Rich-сообщение не отправилось."""
    keys = (await wiki_index())["keys"]
    text = f"<b>{esc(entry['title'])}</b>\n<i>{esc(entry['category'])}</i>"
    for field, title in WIKI_SECTIONS:
        if (entry[field] or "").strip():
            text += f"\n\n<b>{title}</b>\n" + wiki_text_html(entry[field], keys)
    return text[:4000]


WEBAPP_SHORT = os.getenv("WEBAPP_SHORT", "wiki").strip() or "wiki"  # короткое имя Mini App из BotFather (/newapp)


def wiki_entry_markup(entry, viewer: int = 0, chat_id: int = 0):
    """Под карточкой: «Открыть карточку» (сразу откроет предмет в приложении) и «Посмотреть скиллы».
    В личке кнопка web_app открывает приложение на предмете; в группах — ссылка t.me/<бот>/<short>?startapp=e<id>."""
    rows = []
    eid = entry["id"]
    if WEBAPP_URL:
        if chat_id > 0:
            rows.append([InlineKeyboardButton(text="📖 Открыть карточку", web_app=WebAppInfo(url=f"{WEBAPP_URL}#e{eid}"))])
        elif BOT_USERNAME:
            rows.append([InlineKeyboardButton(text="📖 Открыть карточку", url=f"https://t.me/{BOT_USERNAME}/{WEBAPP_SHORT}?startapp=e{eid}")])
    forms = wiki_forms(entry)
    if forms:
        rows.append([btn("({21}) Посмотреть скиллы", f"wk_s_{eid}_{forms[0]}_{viewer}")])
    if not rows:
        return None
    return kb(*rows)


def wiki_skill_nav(entry, form: int, viewer: int):
    forms = wiki_forms(entry)
    rows = []
    if form == 1 and 2 in forms:
        rows.append([btn("({21}) Посмотреть V2 форму", f"wk_s_{entry['id']}_2_{viewer}")])
    if form == 2 and 1 in forms:
        rows.append([btn("({21}) Вернуться к V1", f"wk_s_{entry['id']}_1_{viewer}")])
    rows.append([btn("({63}) Назад", f"wk_b_{entry['id']}_{viewer}")])
    return kb(*rows)


def _rich_body(html_text: str, media: dict) -> dict:
    rich: dict = {"html": html_text, "skip_entity_detection": True}
    if media:
        rich["media"] = [{"id": k, "media": {"type": (v[0] if isinstance(v, tuple) else "photo"),
                                              "media": (v[1] if isinstance(v, tuple) else v)}} for k, v in media.items()]
    return rich


async def _tg_call(method: str, payload: dict) -> dict:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        async with session.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=payload) as resp:
            data = await resp.json(content_type=None)
    if not data.get("ok"):
        raise RuntimeError(data.get("description", f"{method} failed"))
    return data


async def send_rich(chat_id: int, html_text: str, media: dict, thread_id: int | None = None,
                    reply_to: int | None = None, markup=None) -> int | None:
    """sendRichMessage (Bot API 10.1+) напрямую: библиотека может его не знать."""
    payload: dict = {"chat_id": chat_id, "rich_message": _rich_body(html_text, media)}
    if thread_id:
        payload["message_thread_id"] = thread_id
    if reply_to:
        payload["reply_parameters"] = {"message_id": reply_to}
    if markup is not None:
        payload["reply_markup"] = markup.model_dump(exclude_none=True)
    data = await _tg_call("sendRichMessage", payload)
    result = data.get("result")
    return result.get("message_id") if isinstance(result, dict) else None


async def edit_rich(chat_id: int, message_id: int, html_text: str, media: dict, markup=None) -> None:
    payload: dict = {"chat_id": chat_id, "message_id": message_id, "rich_message": _rich_body(html_text, media)}
    if markup is not None:
        payload["reply_markup"] = markup.model_dump(exclude_none=True)
    await _tg_call("editMessageText", payload)


async def wiki_send(chat_id: int, entry, thread_id: int | None = None, reply_to: int | None = None,
                    viewer: int = 0) -> None:
    markup = wiki_entry_markup(entry, viewer, chat_id)
    try:
        html_text, media = await wiki_rich_payload(entry)
        await send_rich(chat_id, html_text, media, thread_id, reply_to, markup)
        return
    except Exception as exc:
        LOG.warning("wiki: Rich-сообщение не отправилось (%s), отправляю обычным", exc)
    from aiogram.types import InputMediaPhoto
    extra: dict = {}
    if thread_id:
        extra["message_thread_id"] = thread_id
    if reply_to:
        extra["reply_parameters"] = {"message_id": reply_to}
    try:
        items = wiki_media_of(entry)
        photos = [i for t, i in items if t == "photo"]
        if len(photos) == 1:
            await B().send_photo(chat_id, photos[0], **extra)
        elif photos:
            await B().send_media_group(chat_id, [InputMediaPhoto(media=f) for f in photos], **extra)
        for t, fid in items:
            if t == "video":
                await B().send_video(chat_id, fid, **extra)
            elif t == "animation":
                await B().send_animation(chat_id, fid, **extra)
    except Exception:
        LOG.exception("wiki: медиа не отправились")
    await B().send_message(chat_id, R(await wiki_plain_html(entry)), reply_markup=markup, **extra)


def wiki_suggest(query: str, keys: dict) -> str:
    near = difflib.get_close_matches(wiki_norm(query), list(keys), n=3, cutoff=0.55)
    return ("Возможно, вы искали: " + ", ".join(near)) if near else "Проверьте название."


async def wiki_where_ok(msg: Message) -> bool:
    """Вики работает в личке и в основном чате (во всех темах); создателю — ещё и в админ-чате."""
    if msg.chat.type == "private":
        return True
    if msg.chat.id == await main_chat():
        return True
    return bool(msg.from_user) and msg.from_user.id == CREATOR_ID and msg.chat.id == await admin_chat()


# ---------- ответы пользователям ----------
@dp.message(Command("wiki"))
async def wiki_cmd(msg: Message):
    args = command_args(msg)
    uid = msg.from_user.id if msg.from_user else 0
    if len(args) == 1 and args[0].lower() in ("on", "off", "вкл", "выкл"):
        if uid != CREATOR_ID:
            await reply(msg, "({15})У вас недостаточно прав")
            return
        on = args[0].lower() in ("on", "вкл")
        await set_config("wiki_on", "1" if on else "0")
        wiki_dirty()
        await reply(msg, f"({{20}})Режим вики {'включён' if on else 'выключен'}.")
        return
    if not await wiki_where_ok(msg):
        return
    idx = await wiki_index()
    if not idx["on"] and uid != CREATOR_ID:
        await reply(msg, "({8})Режим вики сейчас выключен.")
        return
    query = " ".join(args)
    if not query:
        await reply(msg, f"({{39}})<b>Вики</b>\nНапишите <code>/wiki название</code>. В базе записей: {len(set(idx['keys'].values()))}.")
        return
    eid = idx["keys"].get(wiki_norm(query))
    if not eid:
        await reply(msg, f"({{8}})Не нашёл «{esc(query)}». {esc(wiki_suggest(query, idx['keys']))}")
        return
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)
    await wiki_send(msg.chat.id, entry, topic_of(msg), msg.message_id, uid if msg.chat.type != "private" else 0)


async def wiki_trigger(msg: Message):
    """Режим вики включён: сообщение, которое целиком совпадает с названием записи, получает ответ."""
    if not msg.text or not msg.from_user or msg.from_user.is_bot or msg.text.startswith("/") or len(msg.text) > 60:
        return False
    idx = await wiki_index()
    eid = idx["keys"].get(wiki_norm(msg.text)) if idx["on"] else None
    if not eid or not await wiki_where_ok(msg):
        return False
    return {"wiki_id": eid}


@dp.message(wiki_trigger)
async def wiki_auto(msg: Message, wiki_id: int):
    uid = msg.from_user.id
    now = now_ts()
    if uid != CREATOR_ID and now - _wiki_last.get(uid, 0) < WIKI_COOLDOWN:
        return
    _wiki_last[uid] = now
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", wiki_id)
    if entry:
        await wiki_send(msg.chat.id, entry, topic_of(msg), msg.message_id, uid if msg.chat.type != "private" else 0)


async def wiki_edit_view(cb: CallbackQuery, html_text: str, media: dict, markup, plain: str) -> None:
    """Сообщение «проявляет» другую страницу: правим его Rich-сообщением (запасной вариант — обычный текст)."""
    try:
        await edit_rich(cb.message.chat.id, cb.message.message_id, html_text, media, markup)
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            LOG.warning("wiki: edit_rich не удалось (%s), правлю обычным текстом", exc)
            try:
                await cb.message.edit_text(R(plain[:4000]), reply_markup=markup)
            except Exception:
                pass
    try:
        await cb.answer()
    except Exception:
        pass


@dp.callback_query(F.data.startswith("wk_s_"))
async def wk_skill_view(cb: CallbackQuery):
    _, _, eid_s, form_s, viewer_s = cb.data.split("_", 4)
    viewer = int(viewer_s)
    if viewer and cb.from_user.id not in (viewer, CREATOR_ID):
        await cb.answer("Это сообщение открыл другой участник. Напишите свой запрос.", show_alert=True)
        return
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", int(eid_s))
    form = int(form_s)
    pages = wiki_skill_pages(entry, form) if entry else []
    if not pages:
        await cb.answer("Скиллов пока нет.", show_alert=True)
        return
    html_text, media = await wiki_skill_payload(entry, form)
    keys = (await wiki_index())["keys"]
    plain = f"<b>{esc(entry['title'])}</b> — скиллы{' (V2)' if form == 2 else ''}" + "".join(
        f"\n\n<b>{esc(sk['label'])}</b>\n" + wiki_text_html(sk.get("text", ""), keys) for sk in pages)
    await wiki_edit_view(cb, html_text, media, wiki_skill_nav(entry, form, viewer), plain)


@dp.callback_query(F.data.startswith("wk_b_"))
async def wk_back_to_entry(cb: CallbackQuery):
    _, _, eid_s, viewer_s = cb.data.split("_", 3)
    viewer = int(viewer_s)
    if viewer and cb.from_user.id not in (viewer, CREATOR_ID):
        await cb.answer("Это сообщение открыл другой участник.", show_alert=True)
        return
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", int(eid_s))
    if not entry:
        await cb.answer("Записи уже нет", show_alert=True)
        return
    html_text, media = await wiki_rich_payload(entry)
    await wiki_edit_view(cb, html_text, media, wiki_entry_markup(entry, viewer), await wiki_plain_html(entry))


# ---------- наполнение: создатель и редакторы вики ----------
WIKI_EDITOR_IDS_DEFAULT = {7619986694}  # редакторы вики, вшитые в код (дополнительно: /wikiaccess)
_wiki_editors: set[int] = set(WIKI_EDITOR_IDS_DEFAULT)


async def wiki_editors_load() -> None:
    """Редакторы вики из базы (добавленные через /wikiaccess) + вшитые в код."""
    raw = await get_config("wiki_editors")
    try:
        extra = {int(x) for x in json.loads(raw)} if raw else set()
    except (ValueError, TypeError):
        extra = set()
    _wiki_editors.clear()
    _wiki_editors.update(WIKI_EDITOR_IDS_DEFAULT | extra)


def wiki_can_edit(user_id: int) -> bool:
    return user_id == CREATOR_ID or user_id in _wiki_editors


def wk_creator(cb: CallbackQuery) -> bool:
    return wiki_can_edit(cb.from_user.id)


async def wiki_zone(msg: Message) -> bool:
    """Команды наполнения вики: создатель и редакторы вики — в личке с ботом или в админ-чате."""
    LOG.info("wiki_zone: user=%s редактор=%s чат=%s(%s)", msg.from_user and msg.from_user.id,
             bool(msg.from_user and wiki_can_edit(msg.from_user.id)), msg.chat.id, msg.chat.type)
    if not msg.from_user or not wiki_can_edit(msg.from_user.id):
        await reply(msg, "({15})У вас недостаточно прав")
        return False
    if msg.chat.type == "private" or msg.chat.id == await admin_chat():
        return True
    # В основном чате ошибка и неудачная команда удаляются через несколько секунд — со стороны это «игнор».
    # Поэтому дополнительно шлём подсказку в личку.
    LOG.info("wiki: команда редактора %s в чате %s — нужна личка с ботом", msg.from_user.id, msg.chat.id)
    await dm(msg.from_user.id, f"({{39}})Команды вики работают только здесь, в личке с ботом (@{esc(BOT_USERNAME)}). "
                               "Напишите команду сюда, например <code>/wikiadd Название</code>.")
    await reply(msg, "({15})Эта команда работает только в личке с ботом — подсказка отправлена вам в личные сообщения.")
    return False


@dp.message(Command("wikiaccess"))
async def wikiaccess_cmd(msg: Message):
    """/wikiaccess — список редакторов; /wikiaccess add ID; /wikiaccess remove ID (только создатель)."""
    if not await redact_zone(msg):
        return
    args = command_args(msg)
    if len(args) == 2 and args[0].lower() in ("add", "remove") and args[1].lstrip("-").isdigit():
        uid = int(args[1])
        raw = await get_config("wiki_editors")
        try:
            extra = {int(x) for x in json.loads(raw)} if raw else set()
        except (ValueError, TypeError):
            extra = set()
        if args[0].lower() == "add":
            extra.add(uid)
        else:
            extra.discard(uid)
        await set_config("wiki_editors", json.dumps(sorted(extra)))
        await wiki_editors_load()
        if args[0].lower() == "remove" and uid in WIKI_EDITOR_IDS_DEFAULT:
            await reply(msg, "({8})Этот редактор вшит в код — через команду его не убрать, только правкой "
                             "WIKI_EDITOR_IDS_DEFAULT в app.py.")
            return
    rows = await pool().fetch("SELECT user_id, username, full_name FROM known_users WHERE user_id = ANY($1::bigint[])",
                              list(_wiki_editors))
    known = {r["user_id"]: r for r in rows}
    lines = [f"• {mention(i, known[i]['username'], known[i]['full_name']) if i in known else '<code>' + str(i) + '</code>'}"
             f" (<code>{i}</code>)" for i in sorted(_wiki_editors)]
    await reply(msg, "({39})<b>Редакторы вики</b> (кроме создателя):\n" + ("\n".join(lines) or "— пока нет") +
                "\n\n<code>/wikiaccess add ID</code> • <code>/wikiaccess remove ID</code>")


@dp.message(Command("wikiall"))
async def wikiall_cmd(msg: Message):
    """/wikiall — что добавлено в вики: категории, сколько записей и их названия."""
    if not await wiki_zone(msg):
        return
    rows = await pool().fetch("SELECT title, category FROM wiki_entries ORDER BY category, title")
    if not rows:
        await reply(msg, "({8})В вики пока ничего нет.")
        return
    groups: dict[str, list[str]] = {}
    for r in rows:
        groups.setdefault(r["category"], []).append(r["title"])
    blocks = [f"<b>{esc(cat)}</b> — {len(names)}\n<blockquote expandable>{esc(', '.join(names))}</blockquote>"
              for cat, names in groups.items()]
    chunk = []
    for b in blocks:
        if len("\n".join(chunk + [b])) > 3500:
            await reply(msg, "\n".join(chunk))
            chunk = []
        chunk.append(b)
    await reply(msg, f"({{39}})<b>Вики: всего записей {len(rows)}</b>, категорий {len(groups)}\n" + "\n".join(chunk))


def wk_category_markup(prefix: str) -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, name in enumerate(WIKI_CATEGORIES):
        row.append(InlineKeyboardButton(text=name, callback_data=f"{prefix}{i}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


IMG_DOC = F.document.mime_type.in_({"image/png", "image/webp", "image/jpeg", "image/gif"})


def wk_media_item(msg: Message):
    if msg.document and msg.document.mime_type and msg.document.mime_type.startswith("image/"):
        # картинка отправлена как файл — Telegram не сжимает её, прозрачный фон сохраняется
        return ("image", msg.document.file_id)
    if msg.photo:
        return ("photo", msg.photo[-1].file_id)
    if msg.video:
        return ("video", msg.video.file_id)
    if msg.animation:
        return ("animation", msg.animation.file_id)
    return None


async def wiki_upsert(title: str, category: str, aliases: list, obtain: str, description: str, photos: list,
                      videos: list | None = None, skills: list | None = None,
                      stats: str | None = None, notes: str | None = None) -> int:
    """videos / skills / stats / notes = None — оставить как есть у существующей записи."""
    row = await pool().fetchrow(
        """INSERT INTO wiki_entries (title, norm, category, aliases, obtain, description, photos, videos, skills,
                                     stats, notes, updated_at)
           VALUES ($1,$2,$3,$4,$5,$6,$7,COALESCE($8,'[]'),COALESCE($9,'[]'),COALESCE($10,''),COALESCE($11,''),$12)
           ON CONFLICT (norm) DO UPDATE SET title=$1, category=$3, aliases=$4, obtain=$5, description=$6, photos=$7,
                videos=COALESCE($8, wiki_entries.videos), skills=COALESCE($9, wiki_entries.skills),
                stats=COALESCE($10, wiki_entries.stats), notes=COALESCE($11, wiki_entries.notes), updated_at=$12
           RETURNING id""",
        title, wiki_norm(title), category, json.dumps(aliases, ensure_ascii=False), obtain, description,
        json.dumps(photos), None if videos is None else json.dumps(videos),
        None if skills is None else json.dumps(skills, ensure_ascii=False), stats, notes, now_ts())
    wiki_dirty()
    return row["id"]


async def wiki_find(msg: Message, query: str):
    idx = await wiki_index()
    eid = idx["keys"].get(wiki_norm(query))
    if not eid:
        await reply(msg, f"({{8}})Не нашёл «{esc(query)}». {esc(wiki_suggest(query, idx['keys']))}")
        return None
    return await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)


async def wiki_finish_add(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    photos, videos = wiki_split_media(data.get("media", []))
    eid = await wiki_upsert(data["title"], data.get("category", "Другое"), data.get("aliases", []),
                            data.get("obtain", ""), data.get("description", ""), photos, videos,
                            stats=data.get("stats", ""), notes=data.get("notes", ""))
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)
    await reply(msg, f"({{20}})Запись <b>{esc(entry['title'])}</b> сохранена. Так она выглядит у участников:")
    await wiki_send(msg.chat.id, entry, topic_of(msg))


@dp.message(Command("wikiadd"))
async def wikiadd_cmd(msg: Message, state: FSMContext):
    if not await wiki_zone(msg):
        return
    await state.clear()
    title = " ".join(command_args(msg)).strip()[:80]
    if title:
        await state.update_data(title=title)
        await state.set_state(WikiSt.category)
        await reply(msg, f"({{39}})<b>{esc(title)}</b>\nВыберите категорию (или напишите свою).", wk_category_markup("wk_cat_"))
    else:
        await state.set_state(WikiSt.title)
        await reply(msg, "({39})Название новой записи? (/cancel — отмена)")


@dp.message(WikiSt.title, F.text, ~F.text.startswith("/"))
async def wk_title(msg: Message, state: FSMContext):
    await state.update_data(title=msg.text.strip()[:80])
    await state.set_state(WikiSt.category)
    await reply(msg, "({39})Выберите категорию (или напишите свою).", wk_category_markup("wk_cat_"))


async def wk_to_aliases(msg: Message, state: FSMContext, category: str) -> None:
    await state.update_data(category=category[:30])
    await state.set_state(WikiSt.aliases)
    await reply(msg, "({39})Другие названия для поиска (через запятую: русское, сокращения). «-» — пропустить.")


@dp.callback_query(WikiSt.category, F.data.startswith("wk_cat_"))
async def wk_cat_cb(cb: CallbackQuery, state: FSMContext):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await cb.answer()
    await wk_to_aliases(cb.message, state, WIKI_CATEGORIES[int(cb.data.removeprefix("wk_cat_"))])


@dp.message(WikiSt.category, F.text, ~F.text.startswith("/"))
async def wk_cat_text(msg: Message, state: FSMContext):
    await wk_to_aliases(msg, state, msg.text.strip())


@dp.message(WikiSt.aliases, F.text, ~F.text.startswith("/"))
async def wk_aliases(msg: Message, state: FSMContext):
    await state.update_data(aliases=[] if msg.text.strip() == "-" else wiki_split_aliases(msg.text))
    await state.set_state(WikiSt.description)
    await reply(msg, "({39})<b>Описание</b> — бот скопирует сообщение как есть (Premium Emoji, цитаты, ссылки). "
                     "Ссылки на другие записи: <code>[[Mirror Fractal]]</code>. «-» — пропустить.")


@dp.message(WikiSt.description, F.text, ~F.text.startswith("/"))
async def wk_description(msg: Message, state: FSMContext):
    await state.update_data(description="" if msg.text.strip() == "-" else msg.html_text.strip())
    await state.set_state(WikiSt.obtain)
    await reply(msg, "({39})<b>Как получить</b> — коротко и понятно. «-» — пропустить.")


@dp.message(WikiSt.obtain, F.text, ~F.text.startswith("/"))
async def wk_obtain(msg: Message, state: FSMContext):
    await state.update_data(obtain="" if msg.text.strip() == "-" else msg.html_text.strip())
    await state.set_state(WikiSt.stats)
    await reply(msg, "({39})<b>Характеристика</b> (например бонусы аксессуара, урон, кулдаун). «-» — пропустить.")


@dp.message(WikiSt.stats, F.text, ~F.text.startswith("/"))
async def wk_stats(msg: Message, state: FSMContext):
    await state.update_data(stats="" if msg.text.strip() == "-" else msg.html_text.strip())
    await state.set_state(WikiSt.notes)
    await reply(msg, "({39})<b>Примечания</b>. «-» — пропустить.")


@dp.message(WikiSt.notes, F.text, ~F.text.startswith("/"))
async def wk_notes(msg: Message, state: FSMContext):
    await state.update_data(notes="" if msg.text.strip() == "-" else msg.html_text.strip(), media=[])
    await state.set_state(WikiSt.photos)
    await reply(msg, "({39})Отправьте <b>фото и видео</b> по одному (они будут слайд-шоу). Когда закончите — /done. «-» — без медиа.")


@dp.message(WikiSt.photos, F.photo | F.video | F.animation | IMG_DOC)
async def wk_photo(msg: Message, state: FSMContext):
    media = (await state.get_data()).get("media", [])
    media.append(list(wk_media_item(msg)))
    media = media[:WIKI_MAX_MEDIA]
    await state.update_data(media=media)
    await reply(msg, f"({{20}})Принято: {len(media)}/{WIKI_MAX_MEDIA}. Ещё или /done.")


@dp.message(WikiSt.photos, Command("done"))
async def wk_photos_done(msg: Message, state: FSMContext):
    await wiki_finish_add(msg, state)


@dp.message(WikiSt.photos, F.text == "-")
async def wk_photos_skip(msg: Message, state: FSMContext):
    await wiki_finish_add(msg, state)


def wiki_card(entry) -> str:
    aliases = ", ".join(json.loads(entry["aliases"] or "[]")) or "—"
    media = len(wiki_media_of(entry))
    def has(field: str) -> str:
        return "есть" if (entry[field] or "").strip() else "нет"
    skills = json.loads(entry["skills"] or "[]")
    v2 = sum(1 for sk in skills if int(sk.get("form", 1)) == 2)
    return (f"({{39}})<b>{esc(entry['title'])}</b> • {esc(entry['category'])}\n"
            f"<blockquote>Другие названия: {esc(aliases)}\nФото и видео: {media}\n"
            f"Описание: {has('description')} • Как получить: {has('obtain')}\n"
            f"Характеристика: {has('stats')} • Примечания: {has('notes')}\n"
            f"Скиллы: {len(skills) - v2} (V2: {v2})</blockquote>")


def wiki_edit_markup(eid: int) -> InlineKeyboardMarkup:
    def b(text, field):
        return InlineKeyboardButton(text=text, callback_data=f"wk_e_{eid}_{field}")
    return InlineKeyboardMarkup(inline_keyboard=[
        [b("✏️ Название", "title"), b("🏷 Др. названия", "aliases")],
        [b("📂 Категория", "category"), b("⚔️ Скиллы", "skills")],
        [b("📝 Описание", "description"), b("🧭 Как получить", "obtain")],
        [b("📊 Характеристика", "stats"), b("🗒 Примечания", "notes")],
        [b("🖼 Медиа: заменить", "photos"), b("➕ Медиа: добавить", "photosadd")],
        [b("👁 Показать как у участников", "show"), b("🗑 Удалить", "del")],
    ])


@dp.message(Command("wikiedit"))
async def wikiedit_cmd(msg: Message, state: FSMContext):
    if not await wiki_zone(msg):
        return
    await state.clear()
    query = " ".join(command_args(msg))
    if not query:
        await reply(msg, "({8})Укажите запись: <code>/wikiedit Kitsune</code>")
        return
    entry = await wiki_find(msg, query)
    if entry:
        await reply(msg, wiki_card(entry), wiki_edit_markup(entry["id"]))


@dp.message(Command("wikidel"))
async def wikidel_cmd(msg: Message, state: FSMContext):
    if not await wiki_zone(msg):
        return
    query = " ".join(command_args(msg))
    entry = await wiki_find(msg, query) if query else None
    if not entry:
        if not query:
            await reply(msg, "({8})Укажите запись: <code>/wikidel Kitsune</code>")
        return
    await reply(msg, f"({{8}})Удалить запись <b>{esc(entry['title'])}</b>?",
                kb([btn("({20}) Да, удалить", f"wk_del_{entry['id']}"), btn("({14}) Отмена", "wk_cancel")]))


@dp.callback_query(F.data == "wk_cancel")
async def wk_cancel(cb: CallbackQuery):
    if wk_creator(cb):
        await cb.answer("Отменено")
        await _delete_quiet(cb.message)


@dp.callback_query(F.data.startswith("wk_del_"))
async def wk_del(cb: CallbackQuery):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await pool().execute("DELETE FROM wiki_entries WHERE id=$1", int(cb.data.removeprefix("wk_del_")))
    wiki_dirty()
    await cb.answer("Удалено")
    await edit(cb, "({20})Запись удалена.", None)


def wk_thread(cb: CallbackQuery) -> dict:
    return {"message_thread_id": cb.message.message_thread_id} if cb.message.is_topic_message else {}


@dp.callback_query(F.data.startswith("wk_e_"))
async def wk_edit_cb(cb: CallbackQuery, state: FSMContext):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, eid_s, field = cb.data.split("_", 3)
    eid = int(eid_s)
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)
    if not entry:
        await cb.answer("Записи уже нет", show_alert=True)
        return
    await cb.answer()
    if field == "show":
        await wiki_send(cb.message.chat.id, entry, cb.message.message_thread_id if cb.message.is_topic_message else None)
    elif field == "del":
        await cb.message.answer(R(f"({{8}})Удалить запись <b>{esc(entry['title'])}</b>?"),
                                reply_markup=kb([btn("({20}) Да, удалить", f"wk_del_{eid}"), btn("({14}) Отмена", "wk_cancel")]),
                                **wk_thread(cb))
    elif field == "category":
        await cb.message.edit_reply_markup(reply_markup=wk_category_markup(f"wk_ec_{eid}_"))
    elif field == "skills":
        text, markup = wiki_skills_manager(entry)
        await edit(cb, text, markup)
    elif field in ("photos", "photosadd"):
        await state.set_state(WikiSt.edit_photos)
        await state.update_data(eid=eid, media=[], add=(field == "photosadd"))
        await cb.message.answer(R("({39})Отправляйте фото и видео по одному, затем /done. "
                                  + ("Они добавятся к текущим." if field == "photosadd" else "Они заменят текущие.")),
                                **wk_thread(cb))
    else:
        await state.set_state(WikiSt.edit_value)
        await state.update_data(eid=eid, field=field)
        hint = {"title": "новое название", "aliases": "другие названия через запятую",
                "obtain": "текст «Как получить» (скопирую как есть)", "description": "текст описания (скопирую как есть)",
                "stats": "текст «Характеристика» (скопирую как есть)", "notes": "текст «Примечания» (скопирую как есть)"}[field]
        await cb.message.answer(R(f"({{39}})Отправьте {hint}. «-» — очистить."), **wk_thread(cb))


@dp.callback_query(F.data.startswith("wk_ec_"))
async def wk_edit_category(cb: CallbackQuery):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, eid_s, idx_s = cb.data.split("_", 3)
    await pool().execute("UPDATE wiki_entries SET category=$1, updated_at=$2 WHERE id=$3",
                         WIKI_CATEGORIES[int(idx_s)], now_ts(), int(eid_s))
    wiki_dirty()
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", int(eid_s))
    await cb.answer("Готово")
    await edit(cb, wiki_card(entry), wiki_edit_markup(int(eid_s)))


@dp.message(WikiSt.edit_value, F.text, ~F.text.startswith("/"))
async def wk_edit_value(msg: Message, state: FSMContext):
    data = await state.get_data()
    eid, field = data["eid"], data["field"]
    text = msg.text.strip()
    if field == "title":
        if text == "-":
            await reply(msg, "({8})Название нельзя очистить.")
            return
        norm = wiki_norm(text[:80])
        taken = await pool().fetchval("SELECT id FROM wiki_entries WHERE norm=$1 AND id<>$2", norm, eid)
        if taken:
            await reply(msg, "({8})Запись с таким названием уже есть.")
            return
        await pool().execute("UPDATE wiki_entries SET title=$1, norm=$2, updated_at=$3 WHERE id=$4",
                             text[:80], norm, now_ts(), eid)
    elif field == "aliases":
        await pool().execute("UPDATE wiki_entries SET aliases=$1, updated_at=$2 WHERE id=$3",
                             json.dumps([] if text == "-" else wiki_split_aliases(text), ensure_ascii=False), now_ts(), eid)
    else:  # obtain / description: сохраняем как прислали (Premium Emoji, цитаты, жирный, ссылки)
        value = "" if text == "-" else msg.html_text.strip()
        await pool().execute(f"UPDATE wiki_entries SET {field}=$1, updated_at=$2 WHERE id=$3", value, now_ts(), eid)
    wiki_dirty()
    await state.clear()
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)
    await reply(msg, wiki_card(entry), wiki_edit_markup(eid))


@dp.message(WikiSt.edit_photos, F.photo | F.video | F.animation | IMG_DOC)
async def wk_edit_photo(msg: Message, state: FSMContext):
    media = (await state.get_data()).get("media", [])
    media.append(list(wk_media_item(msg)))
    media = media[:WIKI_MAX_MEDIA]
    await state.update_data(media=media)
    await reply(msg, f"({{20}})Принято: {len(media)}/{WIKI_MAX_MEDIA}. Ещё или /done.")


@dp.message(WikiSt.edit_photos, Command("done"))
async def wk_edit_photos_done(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    new = [tuple(i) for i in data.get("media", [])]
    if not new:
        await reply(msg, "({8})Ничего не получено, ничего не изменено.")
        return
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", data["eid"])
    items = (wiki_media_of(entry) + new)[:WIKI_MAX_MEDIA] if data.get("add") else new
    photos, videos = wiki_split_media(items)
    await pool().execute("UPDATE wiki_entries SET photos=$1, videos=$2, updated_at=$3 WHERE id=$4",
                         json.dumps(photos), json.dumps(videos), now_ts(), data["eid"])
    wiki_dirty()
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", data["eid"])
    await reply(msg, wiki_card(entry), wiki_edit_markup(data["eid"]))
    await wiki_send(msg.chat.id, entry, topic_of(msg))


# ---------- скиллы: приёмы (Клики M1, Z, X, C, V, F), форма V1 и V2 ----------
def wiki_skills_manager(entry):
    skills = json.loads(entry["skills"] or "[]")
    lines = [f"{'V2' if int(sk.get('form', 1)) == 2 else 'V1'} • {esc(sk['label'])} — медиа: {len(sk.get('media', []))}"
             for sk in skills]
    text = (f"({{39}})<b>{esc(entry['title'])}</b> — скиллы\n"
            f"<blockquote>{chr(10).join(lines) if lines else 'Приёмов пока нет.'}</blockquote>")
    rows = [[InlineKeyboardButton(text=f"🗑 {'V2' if int(sk.get('form', 1)) == 2 else 'V1'} {sk['label'][:22]}",
                                  callback_data=f"wk_skdel_{entry['id']}_{i}")] for i, sk in enumerate(skills)]
    if len(skills) < WIKI_MAX_SKILLS:
        rows.append([InlineKeyboardButton(text="➕ Добавить приём", callback_data=f"wk_skadd_{entry['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ К записи", callback_data=f"wk_card_{entry['id']}")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data.startswith("wk_card_"))
async def wk_card_cb(cb: CallbackQuery):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    eid = int(cb.data.removeprefix("wk_card_"))
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", eid)
    if entry:
        await edit(cb, wiki_card(entry), wiki_edit_markup(eid))


@dp.callback_query(F.data.startswith("wk_skdel_"))
async def wk_skill_delete(cb: CallbackQuery):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    _, _, eid_s, idx_s = cb.data.split("_", 3)
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", int(eid_s))
    skills = json.loads(entry["skills"] or "[]")
    if 0 <= int(idx_s) < len(skills):
        skills.pop(int(idx_s))
        await pool().execute("UPDATE wiki_entries SET skills=$1, updated_at=$2 WHERE id=$3",
                             json.dumps(skills, ensure_ascii=False), now_ts(), entry["id"])
        entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", entry["id"])
    text, markup = wiki_skills_manager(entry)
    await edit(cb, text, markup)


@dp.callback_query(F.data.startswith("wk_skadd_"))
async def wk_skill_add(cb: CallbackQuery, state: FSMContext):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await state.set_state(WikiSt.sk_form)
    await state.update_data(eid=int(cb.data.removeprefix("wk_skadd_")))
    await cb.answer()
    await cb.message.answer(R("({39})Для какой формы фрукта этот приём?"),
                            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                                InlineKeyboardButton(text="V1 (обычная)", callback_data="wk_skf_1"),
                                InlineKeyboardButton(text="V2 (пробуждённая)", callback_data="wk_skf_2")]]),
                            **wk_thread(cb))


@dp.callback_query(WikiSt.sk_form, F.data.startswith("wk_skf_"))
async def wk_sk_form(cb: CallbackQuery, state: FSMContext):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await state.update_data(form=int(cb.data.removeprefix("wk_skf_")))
    await state.set_state(WikiSt.sk_label)
    await cb.answer()
    rows, row = [], []
    for i, name in enumerate(SKILL_LABELS):
        row.append(InlineKeyboardButton(text=name, callback_data=f"wk_skl_{i}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    await cb.message.answer(R("({39})Выберите приём или напишите своё название (например <code>X — в воздухе</code>)."),
                            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), **wk_thread(cb))


async def wk_sk_ask_text(message: Message, state: FSMContext, label: str) -> None:
    await state.update_data(label=label[:40])
    await state.set_state(WikiSt.sk_text)
    await message.answer(R(f"({{39}})<b>{esc(label)}</b>: описание, характеристика и урон одним сообщением. "
                           "Скопирую как есть (Premium Emoji, цитаты, ссылки). «-» — только медиа."),
                         **({"message_thread_id": message.message_thread_id} if message.is_topic_message else {}))


@dp.callback_query(WikiSt.sk_label, F.data.startswith("wk_skl_"))
async def wk_sk_label_cb(cb: CallbackQuery, state: FSMContext):
    if not wk_creator(cb):
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await cb.answer()
    await wk_sk_ask_text(cb.message, state, SKILL_LABELS[int(cb.data.removeprefix("wk_skl_"))])


@dp.message(WikiSt.sk_label, F.text, ~F.text.startswith("/"))
async def wk_sk_label(msg: Message, state: FSMContext):
    await wk_sk_ask_text(msg, state, msg.text.strip())


@dp.message(WikiSt.sk_text, F.text, ~F.text.startswith("/"))
async def wk_sk_text(msg: Message, state: FSMContext):
    await state.update_data(text="" if msg.text.strip() == "-" else msg.html_text.strip(), media=[])
    await state.set_state(WikiSt.sk_media)
    await reply(msg, "({39})Теперь несколько фото или видео этого приёма по одному, затем /done. «-» — без медиа.")


@dp.message(WikiSt.sk_media, F.photo | F.video | F.animation | IMG_DOC)
async def wk_sk_media(msg: Message, state: FSMContext):
    media = (await state.get_data()).get("media", [])
    media.append(list(wk_media_item(msg)))
    media = media[:WIKI_MAX_MEDIA]
    await state.update_data(media=media)
    await reply(msg, f"({{20}})Принято: {len(media)}/{WIKI_MAX_MEDIA}. Ещё или /done.")


async def wk_sk_finish(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", data["eid"])
    if not entry:
        return
    skills = json.loads(entry["skills"] or "[]")
    skills.append({"form": data.get("form", 1), "label": data["label"], "text": data.get("text", ""),
                   "media": [{"t": t, "id": i} for t, i in data.get("media", [])]})
    await pool().execute("UPDATE wiki_entries SET skills=$1, updated_at=$2 WHERE id=$3",
                         json.dumps(skills[:WIKI_MAX_SKILLS], ensure_ascii=False), now_ts(), entry["id"])
    entry = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", entry["id"])
    text, markup = wiki_skills_manager(entry)
    await reply(msg, text, markup)


@dp.message(WikiSt.sk_media, Command("done"))
async def wk_sk_done(msg: Message, state: FSMContext):
    await wk_sk_finish(msg, state)


@dp.message(WikiSt.sk_media, F.text == "-")
async def wk_sk_skip(msg: Message, state: FSMContext):
    await wk_sk_finish(msg, state)


@dp.message(Command("wikilist"))
async def wikilist_cmd(msg: Message):
    if not await wiki_zone(msg):
        return
    cat = " ".join(command_args(msg)).strip().lower()
    rows = await pool().fetch("SELECT title, category, obtain, description, photos, videos, skills FROM wiki_entries ORDER BY category, title")
    rows = [r for r in rows if not cat or r["category"].lower() == cat]
    if not rows:
        await reply(msg, "({8})Записей нет.")
        return
    lines, last = [], None
    for r in rows:
        if r["category"] != last:
            lines.append(f"\n<b>{esc(r['category'])}</b>")
            last = r["category"]
        has_media = bool(json.loads(r["photos"] or "[]") or json.loads(r["videos"] or "[]"))
        flags = (("🖼" if has_media else "▫️") + ("🧭" if r["obtain"].strip() else "▫️")
                 + ("📝" if r["description"].strip() else "▫️") + ("⚔️" if json.loads(r["skills"] or "[]") else "▫️"))
        lines.append(f"{flags} {esc(r['title'])}")
    chunk = []
    for line in lines:
        if len("\n".join(chunk + [line])) > 3500:
            await reply(msg, "\n".join(chunk))
            chunk = []
        chunk.append(line)
    header = f"({{39}})<b>Вики: записей {len(rows)}</b> (🖼 медиа • 🧭 как получить • 📝 описание • ⚔️ скиллы)"
    await reply(msg, header + "\n" + "\n".join(chunk))


async def wiki_import(entries: list) -> tuple[int, int, int]:
    """Загрузка из JSON. Поля, которых нет в записи, не трогаются. format: "html" — текст уже с разметкой."""
    added = updated = skipped = 0
    for e_ in entries:
        if not isinstance(e_, dict) or not str(e_.get("title", "")).strip():
            skipped += 1
            continue
        title = str(e_["title"]).strip()[:80]
        old = await pool().fetchrow("SELECT * FROM wiki_entries WHERE norm=$1", wiki_norm(title))
        as_html = str(e_.get("format", "")).lower() == "html"

        def text_of(key: str, current: str) -> str:
            if key not in e_ or not str(e_[key] or "").strip():
                return current  # пустое поле в файле не стирает уже написанный текст
            value = str(e_[key] or "").strip()
            return value if as_html else esc(value)

        aliases = e_["aliases"] if "aliases" in e_ else (json.loads(old["aliases"]) if old else [])
        if isinstance(aliases, str):
            aliases = wiki_split_aliases(aliases)
        if str(e_.get("ru", "")).strip():  # русское название — тоже название для поиска
            aliases = [*aliases, str(e_["ru"]).strip()]
        aliases = list(dict.fromkeys(str(a) for a in aliases))
        photos = e_["photos"] if isinstance(e_.get("photos"), list) else (json.loads(old["photos"]) if old else [])
        videos = None
        if isinstance(e_.get("videos"), list):
            videos = [{"t": str(v.get("t", "video")), "id": str(v["id"])} for v in e_["videos"] if isinstance(v, dict) and v.get("id")]
        skills = None
        if isinstance(e_.get("skills"), list):
            skills = []
            for sk in e_["skills"][:WIKI_MAX_SKILLS]:
                if isinstance(sk, dict) and str(sk.get("label", "")).strip():
                    text = str(sk.get("text", "") or "").strip()
                    skills.append({"form": 2 if int(sk.get("form", 1) or 1) == 2 else 1,
                                   "label": str(sk["label"]).strip()[:40], "text": text if as_html else esc(text),
                                   "media": [{"t": str(m.get("t", "video")), "id": str(m["id"])}
                                             for m in sk.get("media", []) if isinstance(m, dict) and m.get("id")]})
        await wiki_upsert(title, str(e_.get("category") or (old["category"] if old else "Другое"))[:30],
                          [str(a) for a in aliases][:20], text_of("obtain", old["obtain"] if old else ""),
                          text_of("description", old["description"] if old else ""), [str(p) for p in photos][:10],
                          videos, skills,
                          stats=text_of("stats", old["stats"] if old else "") if ("stats" in e_ or old) else "",
                          notes=text_of("notes", old["notes"] if old else "") if ("notes" in e_ or old) else "")
        if old:
            updated += 1
        else:
            added += 1
    return added, updated, skipped


async def wiki_seed_if_empty() -> None:
    """Первый запуск: если база вики пуста и рядом лежит wiki_seed.json — загружаем заготовку (фрукты, аксессуары)."""
    if await pool().fetchval("SELECT COUNT(*) FROM wiki_entries") or not os.path.exists(WIKI_SEED):
        return
    with open(WIKI_SEED, encoding="utf-8") as f:
        added, updated, skipped = await wiki_import(json.load(f))
    LOG.info("wiki: загружена заготовка: %s записей", added + updated)


def wiki_cut_black(data: bytes) -> bytes:
    """Чёрный фон по краям картинки становится прозрачным. Заливка идёт только от краёв,
    поэтому тёмные места внутри предмета не трогаются. Возвращает PNG."""
    import io
    from collections import deque
    import numpy as np
    from PIL import Image, ImageFilter
    im = Image.open(io.BytesIO(data)).convert("RGB")
    a = np.asarray(im)
    h, w = a.shape[:2]
    dark = a.max(axis=2) <= 30
    reach = np.zeros((h, w), dtype=bool)
    q: deque = deque()

    def seed(y: int, x: int) -> None:
        if dark[y, x] and not reach[y, x]:
            reach[y, x] = True
            q.append((y, x))

    for x in range(w):
        seed(0, x)
        seed(h - 1, x)
    for y in range(h):
        seed(y, 0)
        seed(y, w - 1)
    while q:
        y, x = q.popleft()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and dark[ny, nx] and not reach[ny, nx]:
                reach[ny, nx] = True
                q.append((ny, nx))
    alpha = Image.fromarray(np.where(reach, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
    out_im = im.convert("RGBA")
    out_im.putalpha(alpha)
    buf = io.BytesIO()
    out_im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


@dp.message(Command("wikialpha"))
async def wikialpha_cmd(msg: Message):
    """/wikialpha — вырезает чёрный фон у фото фруктов и заменяет их на PNG с прозрачностью.
    Старые фото сохраняются в config (wiki_alpha_bak_<id>) на случай отката. Только создатель, в личке.
    /wikialpha all — то же для всех записей с фото."""
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    try:
        import io  # noqa: F401
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        await reply(msg, "({8})Не хватает библиотек. Добавьте <code>pillow</code> и <code>numpy</code> в requirements.txt и задеплойте.")
        return
    from aiogram.types import BufferedInputFile
    everything = (command_args(msg) or [""])[0].lower() == "all"
    rows = await pool().fetch("SELECT id, title, category, photos, videos FROM wiki_entries ORDER BY title")
    todo = [r for r in rows if json.loads(r["photos"] or "[]") and (everything or "фрукт" in (r["category"] or "").lower())]
    if not todo:
        await reply(msg, "({8})Нет записей с фото для обработки.")
        return
    await reply(msg, f"({{61}})Начинаю: записей {len(todo)}. Это может занять несколько минут, по окончании пришлю итог.")
    done, failed = 0, []
    for r in todo:
        photos = json.loads(r["photos"] or "[]")
        videos = [v for v in json.loads(r["videos"] or "[]") if isinstance(v, dict)]
        try:
            new_ids = []
            for fid in photos:
                buf = io.BytesIO()
                await B().download(fid, destination=buf)
                png = await asyncio.to_thread(wiki_cut_black, buf.getvalue())
                sent = await B().send_document(msg.chat.id, BufferedInputFile(png, filename=f"{r['title']}.png"),
                                               disable_notification=True)
                new_ids.append(sent.document.file_id)
                try:
                    await B().delete_message(msg.chat.id, sent.message_id)  # file_id остаётся, чат не засоряем
                except Exception:
                    pass
            await set_config(f"wiki_alpha_bak_{r['id']}", json.dumps({"photos": photos, "videos": videos}))
            new_videos = [{"t": "image", "id": x} for x in new_ids] + videos
            await pool().execute("UPDATE wiki_entries SET photos='[]', videos=$1, updated_at=$2 WHERE id=$3",
                                 json.dumps(new_videos, ensure_ascii=False), now_ts(), r["id"])
            done += 1
        except Exception as exc:
            LOG.warning("wikialpha: %s не обработана: %s", r["title"], exc)
            failed.append(f"{r['title']} ({str(exc)[:80]})")
        await asyncio.sleep(0.5)
    wiki_dirty()
    text = f"({{20}})Готово: обработано записей {done} из {len(todo)}."
    if failed:
        text += "\nНе удалось:\n" + "\n".join(esc(x) for x in failed[:30])
    await reply(msg, text)


@dp.message(Command("wikiimport"))
async def wikiimport_cmd(msg: Message, state: FSMContext):
    if not await redact_zone(msg):
        return
    await state.set_state(WikiSt.import_file)
    await reply(msg, "({39})Отправьте файл <b>.json</b> со списком записей (как в /wikiexport). /cancel — отмена.")


@dp.message(WikiSt.import_file, F.document)
async def wiki_import_file(msg: Message, state: FSMContext):
    try:
        file = await B().get_file(msg.document.file_id)
        raw = (await B().download_file(file.file_path)).read()
        entries = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(entries, list):
            raise ValueError("ожидается список записей [ {...}, {...} ]")
    except Exception as exc:
        await reply(msg, f"({{14}})Не удалось прочитать файл: <code>{esc(exc)}</code>")
        return
    await state.clear()
    added, updated, skipped = await wiki_import(entries)
    await reply(msg, f"({{20}})Импорт завершён: добавлено {added}, обновлено {updated}, пропущено {skipped}.")


@dp.message(Command("wikiexport"))
async def wikiexport_cmd(msg: Message):
    if not await redact_zone(msg):
        return
    from aiogram.types import BufferedInputFile
    rows = await pool().fetch("SELECT * FROM wiki_entries ORDER BY category, title")
    out = [{"title": r["title"], "category": r["category"], "aliases": json.loads(r["aliases"] or "[]"),
            "obtain": r["obtain"], "description": r["description"], "photos": json.loads(r["photos"] or "[]"),
            "stats": r["stats"], "notes": r["notes"],
            "videos": json.loads(r["videos"] or "[]"), "skills": json.loads(r["skills"] or "[]"),
            "format": "html"} for r in rows]
    data = json.dumps(out, ensure_ascii=False, indent=1).encode("utf-8")
    await B().send_document(msg.chat.id, BufferedInputFile(data, filename="wiki_export.json"),
                            caption=f"Записей: {len(out)}. Текст в формате html (Premium Emoji и цитаты сохранены).",
                            **({"message_thread_id": topic_of(msg)} if topic_of(msg) else {}))


# ============================ НАБОР В АДМИНИСТРАЦИЮ ============================
SEARCH_SECONDS = env_int("SEARCH_QUESTION_SECONDS", 60)       # на каждый опрос
SEARCH_OPEN_SECONDS = env_int("SEARCH_OPEN_SECONDS", 180)  # на развёрнутый вопрос: 3 минуты
SEARCH_MAX_QUESTIONS = 50
_tests: dict[int, dict] = {}  # user_id -> идущее прохождение теста (в памяти)


class SearchSt(StatesGroup):
    ct_poll_q = State()
    ct_poll_a = State()
    ct_open_q = State()


def sbtn(text: str, cb: str, style: str | None = None) -> InlineKeyboardButton:
    """Инлайн-кнопка с цветом (style: success — зелёная, danger — красная) и Premium-иконкой из ({N})."""
    b = btn(text, cb)
    kwargs = {"text": b.text, "callback_data": cb}
    if b.icon_custom_emoji_id:
        kwargs["icon_custom_emoji_id"] = b.icon_custom_emoji_id
    if style:
        kwargs["style"] = style
    return InlineKeyboardButton(**kwargs)


async def test_questions() -> list[dict]:
    rows = await pool().fetch("SELECT * FROM admin_test_q ORDER BY pos, id")
    return [{"id": r["id"], "kind": r["kind"], "question": r["question"],
             "options": json.loads(r["options"] or "[]"), "correct": r["correct"]} for r in rows]


def test_summary(qs: list) -> str:
    if not qs:
        return "Вопросов пока нет."
    lines = []
    for i, q in enumerate(qs, 1):
        plain = html.unescape(re.sub(r"<[^>]+>", "", q["question"]))[:50]
        kind = f"опрос, ответов: {len(q['options'])}" if q["kind"] == "poll" else "развёрнутый"
        lines.append(f"{i}. {esc(plain)}… ({kind})")
    return "\n".join(lines)


def createsearch_markup() -> InlineKeyboardMarkup:
    return kb([btn("({39}) Добавить опрос", "ct_add_poll")], [btn("({39}) Добавить развёрнутый вопрос", "ct_add_open")],
              [btn("({14}) Удалить вопрос", "ct_del")], [btn("({39}) Предпросмотр", "ct_view")], [btn("({14}) Закрыть", "ct_close")])


async def createsearch_menu_text() -> str:
    qs = await test_questions()
    polls = sum(1 for q in qs if q["kind"] == "poll")
    return (f"({{61}})<b>Тест для набора в администрацию</b>\n<blockquote>{test_summary(qs)}</blockquote>\n"
            f"Опросов: {polls}, развёрнутых: {len(qs) - polls}. На вопрос — {SEARCH_SECONDS} сек.")


def private_creator(msg: Message) -> bool:
    return msg.chat.type == "private" and bool(msg.from_user) and msg.from_user.id == CREATOR_ID


@dp.message(Command("createsearch"))
async def createsearch_cmd(msg: Message, state: FSMContext):
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    await state.clear()
    await say(msg, await createsearch_menu_text(), createsearch_markup())


async def ct_show_menu(msg: Message) -> None:
    await say(msg, await createsearch_menu_text(), createsearch_markup())


@dp.callback_query(F.data == "ct_close")
async def ct_close(cb: CallbackQuery):
    if cb.from_user.id == CREATOR_ID:
        await _delete_quiet(cb.message)
    await cb.answer()


@dp.callback_query(F.data == "ct_add_poll")
async def ct_add_poll(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    if len(await test_questions()) >= SEARCH_MAX_QUESTIONS:
        await cb.answer("Достигнут максимум вопросов.", show_alert=True)
        return
    await state.set_state(SearchSt.ct_poll_q)
    await cb.answer()
    await say(cb, "({39})<b>Опрос</b>\nПришлите <b>вопрос</b> (до 300 символов).\n"
              f"<i>Бот отправит его опросом на {SEARCH_SECONDS} сек: один ответ, ответы перемешиваются. /cancel — отмена.</i>")


@dp.message(SearchSt.ct_poll_q, F.text, ~F.text.startswith("/"))
async def ct_poll_question(msg: Message, state: FSMContext):
    text = msg.text.strip()
    if len(text) > 300:
        await reply(msg, "({8})Слишком длинный вопрос (максимум 300 символов). Сократите и отправьте снова.")
        return
    await state.update_data(q=text)
    await state.set_state(SearchSt.ct_poll_a)
    await reply(msg, "({39})<b>Ответы</b> — каждый с новой строки (от 2 до 10).\n"
                     "<b>Верный ответ отметьте плюсом в начале</b>, например:\n<blockquote>+Выдать варн по пункту 1.2\nПроигнорировать\nПригласить в личку</blockquote>")


@dp.message(SearchSt.ct_poll_a, F.text, ~F.text.startswith("/"))
async def ct_poll_answers(msg: Message, state: FSMContext):
    lines = [ln.strip() for ln in msg.text.split("\n") if ln.strip()]
    correct = [i for i, ln in enumerate(lines) if ln.startswith("+")]
    options = [ln[1:].strip() if ln.startswith("+") else ln for ln in lines]
    if not 2 <= len(options) <= 10:
        await reply(msg, "({8})Нужно от 2 до 10 ответов, каждый с новой строки.")
        return
    if len(correct) != 1:
        await reply(msg, "({8})Отметьте <b>ровно один</b> верный ответ плюсом в начале строки.")
        return
    if any(len(o) > 100 or not o for o in options):
        await reply(msg, "({8})Каждый ответ — от 1 до 100 символов.")
        return
    data = await state.get_data()
    await state.clear()
    pos = int(await pool().fetchval("SELECT COALESCE(MAX(pos), 0) + 1 FROM admin_test_q"))
    await pool().execute("INSERT INTO admin_test_q (pos, kind, question, options, correct) VALUES ($1,'poll',$2,$3,$4)",
                         pos, data["q"], json.dumps(options, ensure_ascii=False), correct[0])
    await reply(msg, "({20})Опрос добавлен.")
    await ct_show_menu(msg)


@dp.callback_query(F.data == "ct_add_open")
async def ct_add_open(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    if len(await test_questions()) >= SEARCH_MAX_QUESTIONS:
        await cb.answer("Достигнут максимум вопросов.", show_alert=True)
        return
    await state.set_state(SearchSt.ct_open_q)
    await cb.answer()
    await say(cb, "({39})<b>Развёрнутый вопрос</b>\nПришлите ситуацию и вопрос одним сообщением: человек должен описать свои действия. "
                  f"Бот скопирует текст как есть (Premium Emoji, цитаты).\n<i>На ответ — {SEARCH_OPEN_SECONDS} сек. /cancel — отмена.</i>")


@dp.message(SearchSt.ct_open_q, F.text, ~F.text.startswith("/"))
async def ct_open_question(msg: Message, state: FSMContext):
    if len(msg.text) > 2500:
        await reply(msg, "({8})Слишком длинно (максимум 2500 символов).")
        return
    await state.clear()
    pos = int(await pool().fetchval("SELECT COALESCE(MAX(pos), 0) + 1 FROM admin_test_q"))
    await pool().execute("INSERT INTO admin_test_q (pos, kind, question, options, correct) VALUES ($1,'open',$2,'[]',NULL)",
                         pos, msg.html_text.strip())
    await reply(msg, "({20})Развёрнутый вопрос добавлен.")
    await ct_show_menu(msg)


@dp.callback_query(F.data == "ct_del")
async def ct_delete_list(cb: CallbackQuery):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    qs = await test_questions()
    if not qs:
        await cb.answer("Вопросов нет.", show_alert=True)
        return
    rows = [[InlineKeyboardButton(text=f"🗑 {i}. {html.unescape(re.sub(r'<[^>]+>', '', q['question']))[:30]}",
                                  callback_data=f"ct_rm_{q['id']}")] for i, q in enumerate(qs, 1)]
    rows.append([btn("Назад", "ct_menu")])
    await cb.answer()
    await edit(cb, "({14})<b>Какой вопрос удалить?</b>", InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("ct_rm_"))
async def ct_remove(cb: CallbackQuery):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    await pool().execute("DELETE FROM admin_test_q WHERE id=$1", int(cb.data.removeprefix("ct_rm_")))
    await cb.answer("Удалено")
    await edit(cb, await createsearch_menu_text(), createsearch_markup())


@dp.callback_query(F.data == "ct_menu")
async def ct_menu(cb: CallbackQuery):
    if cb.from_user.id == CREATOR_ID:
        await cb.answer()
        await edit(cb, await createsearch_menu_text(), createsearch_markup())


@dp.callback_query(F.data == "ct_view")
async def ct_view(cb: CallbackQuery):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Только создатель.", show_alert=True)
        return
    qs = await test_questions()
    await cb.answer()
    if not qs:
        await say(cb, "({8})Вопросов пока нет.")
        return
    parts = []
    for i, q in enumerate(qs, 1):
        if q["kind"] == "poll":
            opts = "\n".join(f"{'✅' if j == q['correct'] else '▫️'} {esc(o)}" for j, o in enumerate(q["options"]))
            parts.append(f"<b>{i}. Опрос:</b> {esc(q['question'])}\n{opts}")
        else:
            parts.append(f"<b>{i}. Развёрнутый вопрос:</b>\n<blockquote expandable>{q['question']}</blockquote>")
    text = "\n\n".join(parts)
    for chunk in split_html(text, 3500):
        await say(cb, chunk)


# ---------- открыть / закрыть набор ----------
async def current_search():
    sid = await get_config("search_open")
    return await pool().fetchrow("SELECT * FROM admin_search WHERE id=$1 AND closed_at IS NULL", int(sid)) if sid else None


@dp.message(Command("opensearch", "opensearh"))
async def opensearch_cmd(msg: Message):
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    if await current_search():
        await say(msg, "({8})Набор уже открыт. Закрыть: /closesearch")
        return
    qs = await test_questions()
    if not qs:
        await say(msg, "({8})Сначала создайте тест: /createsearch")
        return
    sid = await pool().fetchval("INSERT INTO admin_search (opened_at, questions) VALUES ($1,$2) RETURNING id",
                                now_ts(), json.dumps(qs, ensure_ascii=False))
    await set_config("search_open", sid)
    polls = sum(1 for q in qs if q["kind"] == "poll")
    await say(msg, f"({{20}})<b>Набор открыт.</b>\nВопросов: {len(qs)} (опросов: {polls}, развёрнутых: {len(qs) - polls}), "
                   f"на каждый {SEARCH_SECONDS} сек.\nУчастники начинают через кнопку «О наборах в админ». Закрыть досрочно: /closesearch")


@dp.message(Command("closesearch", "closesearh"))
async def closesearch_cmd(msg: Message):
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    s = await current_search()
    if not s:
        await say(msg, "({8})Набор сейчас не открыт.")
        return
    await pool().execute("UPDATE admin_search SET closed_at=$2 WHERE id=$1", s["id"], now_ts())
    await set_config("search_open", "")
    done = await pool().fetchval("SELECT COUNT(*) FROM admin_attempt WHERE search_id=$1 AND status='finished'", s["id"])
    await say(msg, f"({{20}})<b>Набор закрыт.</b> Прошли тест: {done}. Кто уже начал — сможет закончить.")


# ---------- прохождение теста ----------
async def search_info(msg: Message) -> None:
    s = await current_search()
    if not s:
        await say(msg, "({61})<b>О наборах в админ</b>\nСейчас набор закрыт. Когда он откроется — бот напишет об этом.")
        return
    qs = json.loads(s["questions"])
    await say(msg, f"({{61}})<b>Набор в администрацию открыт</b>\n<blockquote>Вопросов: {len(qs)}. На каждый — "
                   f"{SEARCH_SECONDS} сек, возвращаться назад нельзя.\nУсловие: ни одного активного варна.\n"
                   "Опросы проверяются автоматически, развёрнутые ответы читает создатель.</blockquote>",
              kb([sbtn("({20}) Пройти тест", "srch_start", "success")]))


async def search_blockers(uid: int, s) -> str | None:
    """Почему человеку нельзя проходить тест (None — можно)."""
    if not s:
        return "Набор сейчас закрыт."
    if uid in _tests:
        return "Вы уже проходите тест."
    if uid == CREATOR_ID or await rank_of(uid) > 0:
        return "Вы уже в администрации."
    if await is_banned(uid):
        return "Вы заблокированы и не можете участвовать в наборе."
    if await pool().fetchval("SELECT COUNT(*) FROM warn_logs WHERE user_id=$1 AND is_active", uid):
        return "У вас есть активный варн. Пройти тест можно только без варнов."
    att = await pool().fetchrow("SELECT status FROM admin_attempt WHERE search_id=$1 AND user_id=$2", s["id"], uid)
    if att and att["status"] != "in_progress":
        return "Вы уже проходили тест в этом наборе."
    return None


@dp.callback_query(F.data == "srch_start")
async def srch_start(cb: CallbackQuery):
    s = await current_search()
    why = await search_blockers(cb.from_user.id, s)
    if why:
        await cb.answer()
        await say(cb, f"({{8}}){why}")
        return
    await cb.answer()
    n = len(json.loads(s["questions"]))
    await edit(cb, f"({{61}})<b>Готовы?</b>\n<blockquote>{n} вопросов, на каждый {SEARCH_SECONDS} сек. Паузы и возврата нет. "
                   "Пока идёт тест, другие кнопки меню не работают.</blockquote>",
               kb([sbtn("({20}) Начать", "srch_go", "success")], [BACK()]))


@dp.callback_query(F.data == "srch_go")
async def srch_go(cb: CallbackQuery):
    uid = cb.from_user.id
    s = await current_search()
    why = await search_blockers(uid, s)
    if why:
        await cb.answer()
        await say(cb, f"({{8}}){why}")
        return
    await cb.answer()
    await _delete_quiet(cb.message)
    row = await pool().fetchrow(
        """INSERT INTO admin_attempt (search_id, user_id, started_at, status) VALUES ($1,$2,$3,'in_progress')
           ON CONFLICT (search_id, user_id) DO UPDATE SET started_at=$3, status='in_progress', answers='[]'
           RETURNING id""", s["id"], uid, now_ts())
    _tests[uid] = {"attempt": row["id"], "mode": None, "event": asyncio.Event(), "poll_id": None, "got": None}
    spawn(run_test(uid, cb.message.chat.id, row["id"], json.loads(s["questions"]), cb.from_user))


async def run_test(uid: int, chat_id: int, attempt_id: int, qs: list, user) -> None:
    ses = _tests[uid]
    answers, sent_ids = [], []
    qs = random.sample(qs, len(qs))  # у каждого участника свой порядок вопросов
    try:
        for i, q in enumerate(qs, 1):
            ses.update(event=asyncio.Event(), poll_id=None, got=None, mode=q["kind"], order=None)
            if q["kind"] == "poll":
                order = list(range(len(q["options"])))
                random.shuffle(order)  # разный порядок ответов
                ses["order"] = order
                poll = await B().send_poll(chat_id, question=f"{i}/{len(qs)}. {q['question']}"[:300],
                                           options=[q["options"][j][:100] for j in order], is_anonymous=False,
                                           allows_multiple_answers=False, type="regular", open_period=SEARCH_SECONDS)
                ses["poll_id"] = poll.poll.id
                sent_ids.append(poll.message_id)
                limit = SEARCH_SECONDS
            else:
                sent = await B().send_message(chat_id, R(f"{e(61)}<b>Вопрос {i}/{len(qs)} — развёрнутый</b>\n"
                                                         f"<i>Напишите ответ одним сообщением, у вас {SEARCH_OPEN_SECONDS} сек.</i>\n\n{q['question']}"))
                sent_ids.append(sent.message_id)
                limit = SEARCH_OPEN_SECONDS
            try:
                await asyncio.wait_for(ses["event"].wait(), timeout=limit + 4)
            except asyncio.TimeoutError:
                pass
            if q["kind"] == "poll":
                try:
                    await B().stop_poll(chat_id, sent_ids[-1])
                except Exception:
                    pass
                got = ses["got"]
                shown_correct = ses["order"].index(q["correct"])
                chosen = q["options"][ses["order"][got[0]]] if got else None
                answers.append({"kind": "poll", "question": q["question"], "chosen": chosen,
                                "correct": bool(got) and got[0] == shown_correct})
            else:
                answers.append({"kind": "open", "question": q["question"], "text": ses["got"]})
            ses["mode"] = None
        await pool().execute("UPDATE admin_attempt SET status='finished', finished_at=$2, answers=$3 WHERE id=$1",
                             attempt_id, now_ts(), json.dumps(answers, ensure_ascii=False))
        for mid in sent_ids:  # порядок в личке: вопросы теста убираем
            try:
                await B().delete_message(chat_id, mid)
            except Exception:
                pass
        await B().send_message(chat_id, R(f"{e(20)}<b>Тест завершён.</b> Ответы отправлены администрации, результат придёт сюда."))
        await send_search_result(attempt_id, user, answers)
    except Exception:
        LOG.exception("search test failed")
        await pool().execute("UPDATE admin_attempt SET status='in_progress' WHERE id=$1", attempt_id)
        try:
            await B().send_message(chat_id, R("({8})Тест прервался из-за ошибки. Сообщите создателю."))
        except Exception:
            pass
    finally:
        _tests.pop(uid, None)


async def send_search_result(attempt_id: int, user, answers: list) -> None:
    """Всё одним сообщением в админ-чат + кнопки «Принять» / «Отказать»."""
    polls = [a for a in answers if a["kind"] == "poll"]
    right = sum(1 for a in polls if a["correct"])
    wrong_nums = [str(i) for i, a in enumerate(answers, 1) if a["kind"] == "poll" and not a["correct"]]
    opens = [(i, a) for i, a in enumerate(answers, 1) if a["kind"] == "open"]
    head = (f"{e(61)}<b>Заявка в администрацию #{attempt_id}</b>\n{e(44)} {mention(user.id, user.username, user.full_name)}\n"
            f"Опросы: <b>{right}/{len(polls)}</b>" + (f" (ошибки в №{', '.join(wrong_nums)})" if wrong_nums else "") + "\n")
    budget = 3700 - len(head)
    blocks = []
    for i, a in opens:
        situation = html.unescape(re.sub(r"<[^>]+>", "", a["question"]))
        ans = html.unescape(re.sub(r"<[^>]+>", "", a["text"] or "")) if a["text"] else "— нет ответа —"
        blocks.append((i, esc(situation[:200]), ans))
    per = max(150, budget // max(1, len(blocks)) - 120)  # делим место между ответами
    body = "".join(f"\n<b>Вопрос {i}:</b> <i>{sit}…</i>\n<blockquote expandable>{esc(ans[:per])}</blockquote>" for i, sit, ans in blocks)
    markup = InlineKeyboardMarkup(inline_keyboard=[[sbtn("({20}) Принять", f"srch_ok_{attempt_id}", "success"),
                                                    sbtn("({14}) Отказать", f"srch_no_{attempt_id}", "danger")]])
    try:  # результаты — только создателю в личку
        card = await B().send_message(CREATOR_ID, R(head + body), reply_markup=markup)
    except Exception:
        LOG.exception("test result: не отправлено создателю в личку")
        card = None
    if card:
        await pool().execute("UPDATE admin_attempt SET correct=$2, total=$3, admin_chat=$4, admin_msg=$5 WHERE id=$1",
                             attempt_id, right, len(polls), card.chat.id, card.message_id)


@dp.callback_query(F.data.startswith("srch_ok_") | F.data.startswith("srch_no_"))
async def srch_decide(cb: CallbackQuery):
    if cb.from_user.id != CREATOR_ID:
        await cb.answer("⛔ Решение принимает создатель.", show_alert=True)
        return
    accept = cb.data.startswith("srch_ok_")
    att = await pool().fetchrow("SELECT * FROM admin_attempt WHERE id=$1", int(cb.data.rsplit("_", 1)[1]))
    if not att or att["decision"]:
        await cb.answer("Решение уже принято.", show_alert=True)
        return
    await pool().execute("UPDATE admin_attempt SET decision=$2, decided_by=$3, decided_at=$4 WHERE id=$1",
                         att["id"], "accepted" if accept else "declined", cb.from_user.id, now_ts())
    mark = "✅ <b>Принят(а)</b>" if accept else "❌ <b>Отказано</b>"
    try:
        await cb.message.edit_text(R(cb.message.html_text + f"\n\n{mark} — решил(а) {esc(cb.from_user.full_name)}"), reply_markup=None)
    except Exception:
        pass
    await cb.answer("Готово")
    await dm(att["user_id"], (f"{e(20)}<b>Поздравляем!</b> Вы прошли отбор в администрацию HuBBlox. Скоро с вами свяжутся."
                              if accept else
                              f"{e(14)}<b>К сожалению, отбор в администрацию вы не прошли.</b>\nМожно попробовать в следующем наборе."))


@dp.poll_answer()
async def search_poll_answer(pa: PollAnswer):
    ses = _tests.get(pa.user.id)
    if ses and ses.get("mode") == "poll" and ses.get("poll_id") == pa.poll_id and pa.option_ids:
        ses["got"] = list(pa.option_ids)
        ses["event"].set()


async def open_answer_filter(msg: Message):
    if msg.chat.type != "private" or not msg.text or msg.text.startswith("/") or not msg.from_user:
        return False
    ses = _tests.get(msg.from_user.id)
    return bool(ses and ses.get("mode") == "open" and not ses["event"].is_set())


@dp.message(open_answer_filter)
async def search_open_answer(msg: Message):
    ses = _tests[msg.from_user.id]
    ses["got"] = msg.html_text.strip()[:3000]
    ses["event"].set()


# ============================ О БОТЕ ============================
CHANGELOG = [
    ("3.38.8", "Профиль: комментарий до 1000 символов, сохраняется как отправлено (жирный, курсив, ссылки, Premium Emoji, Rich-статья); фото не принимаются"),
    ("3.38.7", "Скорость кнопок: запись пользователя в базу не на каждое нажатие (кэш на 10 минут), ответ на нажатие отправляется сразу"),
    ("3.38.6", "Вики: если в WEBAPP_URL указан домен без https://, бот сам его добавляет (кнопка «Вики» в меню ставится)"),
    ("3.38.5", "Сток: футер «💬Чат по Blox Fruits | 🕚 стоки 24/7» жирным с премиум-эмодзи и ссылками; футер не пропадает из-за длины подписи"),
    ("3.38.4", "Сток: строка «Следующее обновление» идёт последней, жирным курсивом, с премиум-эмодзи 🕐"),
    ("3.38.3", "Сток: строка «Следующее обновление» выводится обычным эмодзи (без премиум-ID, который мог показываться как текст)"),
    ("3.38.2", "Сток: строка «Следующее обновление» всегда показывается (и у Normal, и у Mirage), не обрезается из-за длины подписи"),
    ("3.38.1", "Сток: новый сток с тем же временем окончания публикуется, а не пропускается как дубликат"),
    ("3.38.0", "Сток: старый сток не показывается как активный (проверка по времени, если нет смены); /stocknow делает свежий запрос и перевыкладывает текущий; ошибки показывают место в коде; /stockcheck сообщает об исчерпании всех аккаунтов"),
    ("3.37.0", "Исключения: /excall — всем участникам основного чата (из базы бота) выдаются права: текст, медиа (фото, видео, файлы, видеосообщения, GIF/стикеры, голосовые, музыка, опросы, предпросмотр ссылок), добавление участников"),
    ("3.36.0", "Исключения: /exc add/remove — участнику выдаются права (текст, медиа, добавление участников), если их сняли вручную, бот возвращает их"),
    ("3.35.2", "Теги: возвращены символы ☆ (Админ) и ✧ (Глав. админ); эмодзи в тегах не используются"),
    ("3.35.1", "Теги: символы статуса заменены на обычные (смайлы в теге Telegram не принимает)"),
    ("3.35.0", "Теги: ☆ Админ, ✧ Глав. админ (пустой тег — название роли), лимит 15 символов; запрос на тег из лички — администрации 2.0 с кнопками; состав администрации в новом формате"),
    ("3.34.1", "Логи: баны и разбаны — в «Bans/unbans», выдача варнов — в «Варны», снятие варнов — в «Снятие варнов»"),
    ("3.34.0", "Новый админ-чат: обновлены номера тем. Статистика HuBBlox: ежедневно (00:00 МСК), по понедельникам — за неделю, 1 числа — за месяц; варны, баны, снятия и разбаны, самые активные модераторы"),
    ("3.33.2", "Команда /leavechat ID (создатель): бот выходит из указанного старого чата; основной и текущий админ-чат защищены"),
    ("3.33.1", "Команда /unbanburst (создатель): снять баны «лимит варнов», выданные после ошибки"),
    ("3.33.0", "Команда /call (в личке создателя): следующее сообщение уходит в темы основного чата — оповещения, чат, морские ивенты, трейды, рейды, триалы, ивенты (кроме добро пожаловать, стока, администрации, правил, купли-продажи)"),
    ("3.32.0", "Вики: цена в фрагментах (f) рядом с долларами, категории с иконками (редактор меняет в приложении), список капсулами с жидким стеклом, поиск закреплён сверху"),
    ("3.31.0", "PvP: исправлено начисление мастери (оно не сохранялось из-за ошибки в запросе к базе), новые аккуратные итоги боя; "
               "профиль: блок Mini-Game с текущим комбо, ник по центру, раскрывающиеся блоки, новые разделители; "
               "Информация: как получать мастери, Bounty/Honor и предметы — раскрывающиеся блоки по стилям, мечам и оружиям"),
    ("3.30.0", "ПВП: в итогах урон, удары и остаток здоровья; первое получение предмета объявляется в чате и в личке с инструкцией; уникальные роли не дают админ-прав и выдают тег автоматически; главный админ получает тег"),
    ("3.29.0", "Профиль: блок Mini-Game (Honor/Bounty, текущее комбо), сворачиваемые блоки стилей боя, мечей и оружий"),
    ("3.28.1", "PvP: мастери начисляется всегда (победитель 10–50, проигравший 10–20); Сердце Левиафана и Shark Anchor выпадают на группу из 5+ с шансом 75%"),
    ("3.29.0", "Мини игры, этап 2: PvP по команде !пвп (комнаты, вызов ответом, кулдаун наград 3/3 на пару), стороны Пират/Моряк с Bounty и Honor, "
               "редактор комбо и статистика, 43 фрукта с шансами из игры, 39 мечей, 14 оружий, 13 стилей боя, крафты, дроп предметов с заявок, "
               "сердце Левиафана и Sanguine Art, Advanced Combat, скрытые способы получения, магазин Permanent-фруктов за Gram; новый профиль"),
    ("3.28.0", "Мини игры, этап 1: гача раз в 2 часа, инвентарь, комбо, создание стилей боя, достижения (мечи и оружия), титулы и сворачиваемые блоки в профиле; настройка эмодзи мечей, оружий и стилей в /addemoji"),
    ("3.27.0", "Вики: возврат назад сохраняет место в списке; вкладки карточки «Обычный», «Мутация», «Скиллы»; скиллы и фото листаются по кругу; настройки: FPS и анимация переключателей"),
    ("3.26.4", "Вики: цена предмета (в долларах) — задаётся в редакторе, показывается зелёным под названием и во вкладках категорий"),
    ("3.26.3", "Вики: кнопка «Вики» в меню открывает приложение сразу; карточка предмета в чате открывается в приложении одним нажатием"),
    ("3.26.2", "Вики: порядок фруктов как в стоке; в приложении редакторы могут создавать категории (меню ☰)"),
    ("3.26.1", "Вики: миниатюры грузятся заметно быстрее, фото подгружаются заранее; кнопка «Добавить запись» у редакторов под панелью; панель макета и кнопки редактора двигаются вместе со страницей"),
    ("3.26.0", "Вики: команда /wikialpha — вырезает чёрный фон у фото фруктов, фото заменяются на PNG с прозрачностью (только создатель, в личке)"),
    ("3.25.1", "Вики: картинки с прозрачным фоном (PNG) отправляются как файл и не теряют прозрачность; фото листаются свайпом внутри плитки, альбом под карточкой, единые капсулы редкости"),
    ("3.22.4", "Диагностика: в лог пишутся команды и проверка прав редакторов вики"),
    ("3.22.3", "Вики: редактор, написавший команду не в личке, получает подсказку в личные сообщения"),
    ("3.22.2", "Вики: доступ к наполнению для редакторов (/wikiaccess), команда /wikiall — что добавлено по категориям"),
    ("3.22.1", "Картинка трейда: Dragon West и Dragon East подбирают свои файлы; названия скинов совпадают с именами файлов, поэтому все скины отображаются на фото"),
    ("3.22.0", "Трейды: Skins фруктов (33 скина) вшиты в код с настройкой эмодзи в /addemoji. Можно выбирать несколько одинаковых фруктов и предметов (×2, ×3, ×4). Из /addemoji убраны разделы рас, Magnet и Dragon — они уже вшиты в код"),
    ("3.21.3", "/profile: надёжнее определяется, на кого ответили (служебное сообщение темы больше не считается ответом)"),
    ("3.21.2", "Исправлено: /profile без ответа теперь показывает профиль того, кто написал команду (в чатах с темами подставлялся чужой). Канал обновлений: бот публикует все версии подряд и не останавливается на ошибке"),
    ("3.21.1", "Тест набора в администрацию: добавлены 35 вопросов (21 опрос и 14 развёрнутых). Красивое оформление постов в канале обновлений. Команда /resendupdates — выложить все обновления заново"),
    ("3.21.0", "Трейды: Dragon West и Dragon East — отдельные кнопки (в Permanent один Dragon), новый фрукт Meme-Meme (только обычные). Комментарий профиля до 400 символов с Premium Emoji. В уведомлениях о стоке у Dragon эмодзи Permanent Dragon. «О боте» показывает 10 последних обновлений, все обновления — в канале @UpdateDuoSup."),
    ("3.20.0", "Эмодзи фруктов/рас/трейдов вшиты в код; Dragon West и Dragon East отдельно (в Permanent — один Dragon); /stockacc — смена аккаунта Parse.bot; исправлена «О боте» (слишком длинное сообщение)."),
    ("3.19.8", "Исправлен запуск на чистой базе: таблица questions создаётся до изменения её колонок."),
    ("3.19.7", "Результаты теста в администрацию («Принять» / «Отказать») приходят создателю в личку, а не в админ-чат."),
    ("3.19.6", "Тема «Купля-продажа» получила те же базовые функции, что и «Чат» (команды варнов/банов и модерации)."),
    ("3.19.5", "Группа HuBBlox: каждый новый сток — новое сообщение; прошлый того же вида меняется на «Истёк» (фон и подпись). Трейды: ограничение соотношения цен и лимит в сутки."),
    ("3.19.4", "Кнопки стока: Обновить/Уведомления, Mirage ↔ Normal, История/Назад; Normal без цвета."),
    ("3.19.3", "Группа HuBBlox: если фото не собралось или подпись слишком длинная — отправляется текст, ошибка пишется в лог; публикация стока больше не откатывается из-за картинки."),
    ("3.19.2", "Группа HuBBlox: сток с картинкой (фото меняется на «Истёк»), Normal и Mirage отдельными сообщениями, без кнопок."),
    ("3.19.1", "Сток в теме HuBBlox: Normal и Mirage отдельными сообщениями. История стока — до 20 записей на фрукт (старые удаляются). Фото Mirage стока: фрукты на высоте Y −230."),
    ("3.19.0", "Сток: картинка (фон Normal/Mirage, активный/завершённый, до 7 фруктов), кнопки Mirage/Normal, Обновить, Уведомления, История стока; подсветка выбранных фруктов зелёным вместо ✅. Трейд: масштаб предметов 30%."),
    ("3.18.3", "Тест набора: ответы на развёрнутые вопросы больше не уходят в приветствие; вопросы идут в случайном порядке у каждого."),
    ("3.18.2", "Набор в админ: до 50 вопросов; развёрнутый вопрос — 3 минуты, опрос — 1 минута."),
    ("3.18.1", "Команда /seasont — сезонный фон трейдов (вручную или «Авто»). Картинки предметов ищутся во всех папках trade_assets; в логе видно, какого файла нет."),
    ("3.18.0", "Выбранные кнопки подсвечиваются зелёным вместо ✅ (трейды, рейды, права). Трейд: картинка сверху карточки (Rich), текст ниже."),
    ("3.17.0", "Трейд: картинка — фон сезона, 4 предмета «Отдаю» слева и 4 «Хочу взамен» справа, фото из папки trade_assets (см. README). Зависимость: pillow."),
    ("3.16.2", "Поиск трейда: то же меню, что и при создании, выбор одного предмета; ищет среди того, что отдают (не среди «хочу взамен»)."),
    ("3.16.1", "Трейды: два шага — «Отдаю» и «Хочу взамен» (до 4 предметов в каждом); свои Premium Emoji для Permanent-фруктов (/addemoji → Эмодзи Permanent фруктов)."),
    ("3.16", "Трейды: заявка собирается кнопками (Gamepass / Fruit / Skins / Прочее, до 4 предметов), текстом писать нельзя, КД 5 минут; /redacttrade — каталог предметов; Premium Emoji предметов через /addemoji; кнопка Roblox теперь во всех заявках."),
    ("3.15", "Все «Назад» и «Отмена» — красные с новыми иконками; «Отказать» в вопросах; кнопка «Перейти в Roblox» внутри профиля и заявок; правила Rich копируются цельным сообщением; новое приветствие."),
    ("3.14.1", "Автоварны по пунктам: ссылки — 3.1, спам — 3.2, бан по лимиту варнов 4/4 — 3.3."),
    ("3.14", "Варны: таймер 7 суток со стеком (последний варн идёт, прежние заморожены); логи выдачи и снятия — в отдельные темы; правила копируются Rich-сообщением как есть с версией после заголовка; кнопка Roblox внутри заявки."),
    ("3.13", "Сток: сообщение привязано к 4-часовому окну Normal (без чужих и истёкших Mirage), автосток работает только в одном экземпляре бота, /stockclean."),
    ("3.12", "Заявки: общий раздел «Заявки», морские ивенты и ивенты (Rich-публикация, «Помочь» с подтверждением), «Мои заявки», «Помощь»; новый эмодзи 👤."),
    ("3.11", "Набор в администрацию: /createsearch, /opensearch, /closesearch, тест опросами и развёрнутыми ответами; правила в Rich-формате; «О боте»."),
    ("3.10", "Меню под строкой ввода (2 страницы), «Мои нарушения» с датами, кнопка «Вики»."),
    ("3.9", "Вики: фото, видео, скиллы (V1/V2), характеристики, русские названия, ссылки между статьями."),
    ("3.8", "Вопрос-ответ: админ берёт вопрос, ответ оформляется цитатой; чистая личка."),
    ("3.6", "Сток одним сообщением на период Normal (Mirage дописывается в него)."),
    ("3.5", "Права админов в /adminpanel, защита апелляций, антиспам, КД на вопросы."),
    ("3.2", "/off для заявок, автозавершение заявок через 24 часа, /adminpanel, антиспам."),
    ("3.1", "Несколько аккаунтов Parse.bot с переключением, уведомления «сток истёк», Magnet."),
]


UPDATES_CHANNEL = "@UpdateDuoSup"
UPDATES_URL = "https://t.me/UpdateDuoSup"
ABOUT_RECENT = 10  # сколько последних обновлений показываем в «О боте» (все — в канале)


def about_text() -> str:
    """«О боте»: 10 последних обновлений в цитате. Полный список бот публикует в канале UpdateDuoSup."""
    head = (f"({{61}})<b>DuoSup</b> • версия {BOT_VERSION}\n"
            f"Владелец: @{CREATOR_USERNAME}\nРазработка: Claude (Anthropic) по заданию владельца\n"
            "Технологии: Python, aiogram 3, PostgreSQL, Railway\n\n"
            f"<b>Последние обновления</b>\n")
    items = "\n".join(f"<b>v{v}</b> — {esc(t)}" for v, t in CHANGELOG[:ABOUT_RECENT])
    text = f"{head}<blockquote expandable>{items}</blockquote>\nВсе обновления: {UPDATES_URL}"
    return text[:4000] if len(re.sub(r"<[^>]+>", "", text)) > 4000 else text


def about_markup() -> InlineKeyboardMarkup:
    return kb([btn("Все обновления", url=UPDATES_URL)])


def update_post_html(version: str, text: str) -> str:
    """Красивый пост для канала: заголовок, пункты списком в цитате, хэштеги. Эмодзи — через ({N})."""
    parts = [p.strip().rstrip(".;").strip() for p in re.split(r"(?<=[.;])\s+", text) if p.strip()]
    bullets = "\n".join(f"▫️ {esc(p)}" for p in parts) or esc(text)
    tag = "v" + re.sub(r"\D", "_", version)
    return (f"({{61}}) <b>DuoSup • версия {esc(version)}</b>\n"
            f"<i>Обновление бота</i>\n"
            f"{SEP}\n"
            f"<blockquote>{bullets}</blockquote>\n"
            f"{SEP}\n"
            f"({{20}}) <b>@{esc(BOT_USERNAME)}</b>  •  #{tag} #обновление")


async def send_update_post(version: str, text: str) -> None:
    """Отправка поста: с Premium Emoji; если Telegram не принял — с обычными эмодзи; при флуд-лимите ждём."""
    body = update_post_html(version, text)
    plain = body.replace("({61})", "🤖").replace("({20})", "✅")
    last: Exception | None = None
    for attempt in range(4):
        for variant in (R(body), plain):
            try:
                await B().send_message(UPDATES_CHANNEL, variant, disable_web_page_preview=True)
                return
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
                last = exc
                break  # повторим тот же вариант на следующем круге
            except TelegramForbiddenError:
                raise
            except TelegramBadRequest as exc:
                if "chat not found" in str(exc).lower():
                    raise
                last = exc  # пробуем следующий вариант (без Premium Emoji)
        else:
            break
    if last:
        raise last


async def publish_changelog(force: bool = False) -> int:
    """Публикует в канале ВСЕ версии, которых там ещё нет (старые → новые). Одна ошибка не останавливает остальные."""
    raw = "" if force else await get_config("changelog_posted")
    try:
        posted = set(json.loads(raw)) if raw else set()
    except ValueError:
        posted = set()
    if force:
        await set_config("changelog_posted", "")
    sent, failed = 0, []
    for v, t in reversed(CHANGELOG):
        if v in posted:
            continue
        try:
            await send_update_post(v, t)
        except (TelegramForbiddenError, TelegramBadRequest) as exc:
            if "chat not found" in str(exc).lower() or isinstance(exc, TelegramForbiddenError):
                LOG.warning("канал обновлений недоступен (%s) — проверьте, что бот админ канала с правом писать", exc)
                break
            LOG.warning("канал обновлений: v%s не опубликована (%s)", v, exc)
            failed.append(v)
            continue
        except Exception as exc:
            LOG.warning("канал обновлений: v%s не опубликована (%s)", v, exc)
            failed.append(v)
            continue
        posted.add(v)
        sent += 1
        await set_config("changelog_posted", json.dumps(sorted(posted)))
        await asyncio.sleep(3)  # не упираться в лимит Telegram на частоту сообщений в канале
    if failed:
        LOG.warning("канал обновлений: не опубликованы %s — повтор при следующем запуске", ", ".join(failed))
    return sent


@dp.message(Command("resendupdates"))
async def resendupdates_cmd(msg: Message):
    """/resendupdates — заново опубликовать все обновления в канале в новом оформлении (создатель, личка)."""
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    await reply(msg, "({61})Публикую все обновления в канале заново. Старые сообщения в канале удалите вручную, "
                     "чтобы не было дублей.")
    sent = await publish_changelog(force=True)
    await reply(msg, f"({{20}})Опубликовано обновлений: {sent} из {len(CHANGELOG)}.")


@dp.message(Command("about"))
async def about_cmd(msg: Message):
    await say(msg, about_text(), about_markup())


# ================================ ЗАЯВКИ (меню под строкой ввода) ================================
RICH_APP_KINDS = {"sea", "event", "raid", "trial", "trade"}  # у всех есть кнопка Roblox внутри текста


class AppSt(StatesGroup):
    hub = State()      # меню «Заявки»
    types = State()    # выбор типа заявки
    pick = State()     # выбор ивента при создании
    find = State()     # выбор ивента при поиске
    count = State()    # число игроков (морские ивенты)
    comment = State()  # комментарий


def rbi(label: str, icon_id: str | None = None, style: str | None = None) -> KeyboardButton:
    kwargs: dict = {}
    if icon_id:
        kwargs["icon_custom_emoji_id"] = str(icon_id)
    if style:
        kwargs["style"] = style
    return KeyboardButton(text=label, **kwargs)


def rk(rows: list) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def btn_text(msg: Message) -> str:
    return re.sub(r"^[^\w]+", "", msg.text or "").strip()


def back_row() -> list:
    return [rbi("Назад", RM_ICONS["back"], "danger")]


def apps_hub_kb() -> ReplyKeyboardMarkup:
    return rk([[rbi("Создать заявку", RM_ICONS["create"]), rbi("Найти заявку", RM_ICONS["find"])],
               [rbi("Мои заявки", RM_ICONS["mine"])],
               [rbi("Назад", RM_ICONS["back"], "danger"), rbi("Помощь", RM_ICONS["help"], "success")]])


def app_types_kb() -> ReplyKeyboardMarkup:
    return rk([[rbi("Морские ивенты", RM_ICONS["sea"])], [rbi("Ивенты", RM_ICONS["events"])],
               [rbi("Трейды", RM_ICONS["trade"])], [rbi("Триалы", RM_ICONS["trial"])],
               [rbi("Рейды", RM_ICONS["raid"])], back_row()])


def sea_events_kb() -> ReplyKeyboardMarkup:
    rows = [[rbi(name, PREMIUM_EMOJI.get(n))] for key, (name, n) in SEA_EVENTS.items() if key != "other"]
    return rk(rows + [back_row()])


def events_kb() -> ReplyKeyboardMarkup:
    return rk([[rbi(name, PREMIUM_EMOJI.get(n))] for key, (name, n) in EVENTS.items()] + [back_row()])


def counts_kb() -> ReplyKeyboardMarkup:
    return rk([[rbi("2"), rbi("3"), rbi("4"), rbi("5")], [rbi("6"), rbi("7"), rbi("8"), rbi("9")],
               [rbi("10"), rbi("11"), rbi("12"), rbi("Назад", RM_ICONS["back"], "danger")]])


def comment_kb() -> ReplyKeyboardMarkup:
    return rk([back_row()])


def event_table(kind: str) -> dict:
    return SEA_EVENTS if kind == "sea" else EVENTS


def find_event(kind: str, text: str):
    for key, (name, _n) in event_table(kind).items():
        if key != "other" and name.lower() == text.lower():
            return key, name
    return None, None


APP_HELP_TEXT = (
    "({77})<b>Как работают заявки</b>\n<blockquote>"
    "• <b>Создать заявку</b> — выберите тип, ивент и (для морских ивентов) число игроков, потом напишите комментарий. "
    "Заявка появится в нужной теме чата.\n"
    "• <b>Заявка действует 24 часа</b> и потом завершается сама. Раньше завершить можно в «Мои заявки».\n"
    "• Кто хочет помочь, нажимает «Помочь» под заявкой и подтверждает. Его имя появится в списке помощников, "
    "а вам придёт сообщение сюда.\n"
    "• <b>Найти заявку</b> — все активные заявки по выбранному ивенту, с переходом к ним.\n"
    "• Ник Roblox укажите в профиле — под заявкой появится ссылка на ваш профиль.</blockquote>")


async def to_hub(msg: Message, state: FSMContext, text: str = "({77})<b>Заявки</b>\nВыберите действие.") -> None:
    await state.clear()
    await state.set_state(AppSt.hub)
    await say(msg, text, apps_hub_kb())


async def my_apps_view(uid: int):
    rows = await pool().fetch("SELECT * FROM applications WHERE user_id=$1 AND status<>'closed' ORDER BY id DESC LIMIT 15", uid)
    if not rows:
        return "({14})У вас нет активных заявок.", None
    lines, buttons = [], []
    chat_id = await main_chat()
    for r in rows:
        p = json_payload(r["payload"])
        helpers = p.get("helpers", [])
        if r["kind"] in ("sea", "event"):
            table = event_table(r["kind"])
            emoji_n = table.get(p.get("event"), ("", 49))[1] or 49
            label = f"{p.get('event_name')} {num(r['id'])}"
        else:
            emoji_n = KIND_EMOJI[r["kind"]]
            label = f"{KIND_TITLE[r['kind']]} {num(r['id'])}"
        status = f"заявка взята ({len(helpers)})" if helpers else f"активна {e(62)}"
        lines.append(f"{e(emoji_n)} {esc(label)} — {status}")
        url = msg_url(chat_id, r["chat_message_id"]) if chat_id and r["chat_message_id"] else None
        row = [InlineKeyboardButton(text=f"Завершить {num(r['id'])}", callback_data=f"appf_{r['id']}")]
        if url:
            row.insert(0, btn(f"({{26}}) {num(r['id'])}", url=url))
        buttons.append(row)
    return "({77})<b>Ваши активные заявки</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>", InlineKeyboardMarkup(inline_keyboard=buttons)


@dp.message(AppSt.hub, F.text, ~F.text.startswith("/"))
async def app_hub(msg: Message, state: FSMContext):
    t = btn_text(msg)
    if t in ("Создать заявку", "Найти заявку"):
        await state.update_data(mode="create" if t == "Создать заявку" else "find")
        await state.set_state(AppSt.types)
        await say(msg, f"({{77}})<b>{t}</b>\nВыберите тип заявки:", app_types_kb())
    elif t == "Мои заявки":
        text, markup = await my_apps_view(msg.from_user.id)
        await say(msg, text, markup)
    elif t == "Помощь":
        await say(msg, APP_HELP_TEXT)
    elif t == "Назад":
        await state.clear()
        await say(msg, MAIN_TEXT, reply_menu(1))


LEGACY_APP_TYPES = {"Трейды": ("trade", 48, "trade_create", "trade_find"), "Рейды": ("raid", 69, "menu_raid", "raid_find"),
                    "Триалы": ("trial", 71, "menu_trial", "trial_find")}


@dp.message(AppSt.types, F.text, ~F.text.startswith("/"))
async def app_types(msg: Message, state: FSMContext):
    t = btn_text(msg)
    mode = (await state.get_data()).get("mode", "create")
    if t == "Назад":
        await to_hub(msg, state)
    elif t in ("Морские ивенты", "Ивенты"):
        kind = "sea" if t == "Морские ивенты" else "event"
        await state.update_data(kind=kind)
        await state.set_state(AppSt.pick if mode == "create" else AppSt.find)
        await say(msg, f"({{{80 if kind == 'sea' else 72}}})<b>Выберите ивент</b>", sea_events_kb() if kind == "sea" else events_kb())
    elif t in LEGACY_APP_TYPES:  # трейды, рейды и триалы пока работают по-старому (кнопкой под сообщением)
        _k, n, cb_create, cb_find = LEGACY_APP_TYPES[t]
        await say(msg, f"({{{n}}})<b>{t}</b>", kb([btn(f"({{{n}}}) Продолжить", cb_create if mode == "create" else cb_find)]))


async def ask_comment(msg: Message, state: FSMContext) -> None:
    await state.set_state(AppSt.comment)
    urow = await user_row(msg.from_user.id)
    text = "({24}) Напишите комментарий к заявке."
    if not (urow and urow["roblox_username"]):
        text += "\n<blockquote>У вас не указан ник в профиле, его можно указать по желанию.</blockquote>"
    await say(msg, text, comment_kb())


@dp.message(AppSt.pick, F.text, ~F.text.startswith("/"))
async def app_pick(msg: Message, state: FSMContext):
    t = btn_text(msg)
    data = await state.get_data()
    kind = data.get("kind", "sea")
    if t == "Назад":
        await state.set_state(AppSt.types)
        await say(msg, "({77})<b>Создать заявку</b>\nВыберите тип заявки:", app_types_kb())
        return
    key, name = find_event(kind, t)
    if not key:
        return
    await state.update_data(event=key, event_name=name)
    if kind == "sea":
        await state.set_state(AppSt.count)
        await say(msg, "({80})<b>Выберите количество игроков</b>", counts_kb())
    else:
        await ask_comment(msg, state)


@dp.message(AppSt.count, F.text, ~F.text.startswith("/"))
async def app_count(msg: Message, state: FSMContext):
    t = btn_text(msg)
    if t == "Назад":
        await state.set_state(AppSt.pick)
        await say(msg, "({80})<b>Выберите ивент</b>", sea_events_kb())
    elif t.isdigit() and 2 <= int(t) <= 12:
        await state.update_data(count=int(t))
        await ask_comment(msg, state)


@dp.message(AppSt.comment, F.text, ~F.text.startswith("/"))
async def app_comment(msg: Message, state: FSMContext):
    t = btn_text(msg)
    data = await state.get_data()
    kind = data.get("kind", "sea")
    if t == "Назад":
        if kind == "sea":
            await state.set_state(AppSt.count)
            await say(msg, "({80})<b>Выберите количество игроков</b>", counts_kb())
        else:
            await state.set_state(AppSt.pick)
            await say(msg, "({72})<b>Выберите ивент</b>", events_kb())
        return
    payload = {"event": data["event"], "event_name": data["event_name"], "comment": clean_comment(msg.text), "helpers": []}
    if kind == "sea":
        payload["count"] = data.get("count")
    app_id = await create_application(kind, msg.from_user.id, payload)
    if not app_id:
        await to_hub(msg, state, NO_MAIN)
        return
    link, icon, title = (LINKS["sea"], 80, "Морские ивенты") if kind == "sea" else (LINKS["events"], 72, "Ивенты")
    await to_hub(msg, state, f"{e(20)} Ваша заявка опубликована в теме <a href=\"{link}\">{e(icon)} {title}</a>\n"
                             f"{e(19)} Заявка действует в течение 24 часов.")


@dp.message(AppSt.find, F.text, ~F.text.startswith("/"))
async def app_find(msg: Message, state: FSMContext):
    t = btn_text(msg)
    kind = (await state.get_data()).get("kind", "sea")
    if t == "Назад":
        await state.set_state(AppSt.types)
        await say(msg, "({77})<b>Найти заявку</b>\nВыберите тип заявки:", app_types_kb())
        return
    key, name = find_event(kind, t)
    if not key:
        return
    rows = await pool().fetch("SELECT * FROM applications WHERE kind=$1 AND status<>'closed' AND payload->>'event'=$2 "
                              "ORDER BY id DESC LIMIT 15", kind, key)
    if not rows:
        await say(msg, f"({{14}})По ивенту «{esc(name)}» сейчас нет активных заявок.")
        return
    chat_id = await main_chat()
    buttons = []
    for r in rows:
        p = json_payload(r["payload"])
        k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", r["user_id"])
        who = f"@{k['username']}" if k and k["username"] else ((k and k["full_name"]) or str(r["user_id"]))
        label = f"{num(r['id'])} • {who}" + (f" • {p['count']} игр." if p.get("count") else "")
        url = msg_url(chat_id, r["chat_message_id"]) if chat_id and r["chat_message_id"] else None
        if url:
            buttons.append([btn(label, url=url)])
    await say(msg, f"({{39}})<b>{esc(name)}</b>\nАктивных заявок: {len(rows)}",
              InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None)


def _user_link(uid: int, username: str | None, full_name: str | None) -> str:
    if username:
        return f'<a href="https://t.me/{esc(username)}">@{esc(username)}</a>'
    return f'<a href="tg://user?id={uid}">{esc(full_name or str(uid))}</a>'


async def app_rich_html(app) -> str:
    """Заявка в Rich-формате: заголовок, номер, автор, профиль Roblox, участники, комментарий-цитата, помощники, статус."""
    from urllib.parse import quote
    p = json_payload(app["payload"])
    uid = app["user_id"]
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
    urow = await user_row(uid)
    plain_author = f"@{k['username']}" if k and k["username"] else ((k and k["full_name"]) or str(uid))
    icon_n = (SEA_EVENTS if app["kind"] == "sea" else EVENTS).get(p.get("event"), ("", 49))[1] or 49
    status = {"active": f"{e(62)} <b>Заявка активна</b>", "taken": f"{e(62)} <b>Заявка активна</b>",
              "closed": f"{e(20)} <b>Заявка завершена</b>"}[app["status"] if app["status"] in ("active", "taken", "closed") else "active"]
    parts = [f"<h2>{e(icon_n)} {esc(p.get('event_name', ''))}</h2>", f"<p>Номер заявки: <b>{num(app['id'])}</b></p>",
             f"<p>{SEP}</p>", f"<p>{e(44)} Заявка от {_user_link(uid, k and k['username'], k and k['full_name'])}</p>"]
    nick = urow and urow["roblox_username"]
    if nick:
        parts.append(f'<p>{e(87)} <a href="https://www.roblox.com/user.aspx?username={quote(nick)}">Перейти в профиль Roblox</a></p>')
    if app["kind"] == "sea" and p.get("count"):
        parts.append(f"<p>Кол-во участников: <b>{p['count']}</b></p>")
    if p.get("comment"):
        lines = "".join(f"<p>{esc(ln)}</p>" for ln in str(p["comment"]).split("\n") if ln.strip())
        parts.append(f"<p>🗣️ Комментарий:</p><blockquote>{lines}<cite>Автор: {esc(plain_author)}</cite></blockquote>")
    parts += [f"<p>{SEP}</p>", "<p><b>Помощники:</b></p>"]
    helpers = p.get("helpers", [])
    if helpers:
        items = []
        for h in helpers:
            kh = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", h)
            items.append(f"<li>{_user_link(h, kh and kh['username'], kh and kh['full_name'])}</li>")
        parts.append("<ul>" + "".join(items) + "</ul>")
    else:
        parts.append("<p><i>пока никого</i></p>")
    parts += [f"<p>{SEP}</p>", f"<p>{status}</p>"]
    return "".join(parts)


# ===================== ВАРНЫ: ТАЙМЕР 7 СУТОК СО СТЕКОМ =====================
WARN_TTL = 7 * 24 * 3600  # варн снимается сам через 7 суток


def plan_reflow(rows: list, now: int) -> list:
    """Таймер идёт только у ПОСЛЕДНЕГО варна, остальные заморожены (остаток сохранён).
    Новый варн замораживает прежний, а когда последний снят или истёк — размораживается предыдущий.
    rows: активные варны пользователя по порядку выдачи. Возвращает [(id, expires_at, remaining)]."""
    updates = []
    if not rows:
        return updates
    for r in rows[:-1]:
        if r["expires_at"] is not None:  # шёл таймер — замораживаем с остатком
            updates.append((r["id"], None, max(0, r["expires_at"] - now)))
        elif r["remaining"] is None:  # старый варн без таймера: не меньше суток
            updates.append((r["id"], None, max(r["created_at"] + WARN_TTL - now, 86400)))
    top = rows[-1]
    if top["expires_at"] is None:  # последний варн — запускаем (или размораживаем) таймер
        left = top["remaining"] if top["remaining"] is not None else max(top["created_at"] + WARN_TTL - now, 86400)
        updates.append((top["id"], now + left, None))
    return updates


async def warn_reflow(conn, user_id: int, now: int) -> None:
    rows = [dict(r) for r in await conn.fetch(
        "SELECT id, created_at, expires_at, remaining FROM warn_logs WHERE user_id=$1 AND is_active ORDER BY id", user_id)]
    for wid, expires_at, remaining in plan_reflow(rows, now):
        await conn.execute("UPDATE warn_logs SET expires_at=$2, remaining=$3 WHERE id=$1", wid, expires_at, remaining)


def fmt_left(seconds: int) -> str:
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    parts = ([f"{days} д"] if days else []) + ([f"{hours} ч"] if hours else []) + ([f"{minutes} мин"] if minutes and not days else [])
    return " ".join(parts) or "меньше минуты"


async def warns_migrate() -> None:
    """Старые варны (до таймера) получают таймер: у последнего запущен, у остальных заморожен."""
    for r in await pool().fetch("SELECT DISTINCT user_id FROM warn_logs WHERE is_active AND expires_at IS NULL AND remaining IS NULL"):
        async with pool().acquire() as conn:
            async with conn.transaction():
                await warn_reflow(conn, r["user_id"], now_ts())


async def expire_warns_once() -> None:
    now = now_ts()
    rows = await pool().fetch(
        """SELECT w.id, w.user_id, w.warn_number FROM warn_logs w JOIN users u ON u.user_id = w.user_id
           WHERE w.is_active AND w.expires_at IS NOT NULL AND w.expires_at <= $1 AND NOT u.banned ORDER BY w.id""", now)
    for r in rows:
        uid = r["user_id"]
        number = left = nxt = None
        async with lock_for("warn", uid):
            async with pool().acquire() as conn:
                async with conn.transaction():
                    res = await conn.execute(
                        "UPDATE warn_logs SET is_active=FALSE, removed_at=$2, removed_reason='expired' "
                        "WHERE id=$1 AND is_active AND expires_at IS NOT NULL AND expires_at <= $2", r["id"], now)
                    if res.endswith(" 0"):
                        continue
                    left = await conn.fetchval("UPDATE users SET warns=GREATEST(warns-1,0) WHERE user_id=$1 RETURNING warns", uid)
                    number = num(await next_number(conn, "unwarn_counter"))
                    await conn.execute(
                        """INSERT INTO unwarn_logs (user_id, unwarn_number, moderator_id, chat_id, message_id, created_at)
                           VALUES ($1,$2,$3,$4,NULL,$5)""", uid, number, B().id, await main_chat() or 0, now)
                    await warn_reflow(conn, uid, now)  # предыдущий варн размораживается
                    nxt = await conn.fetchrow(
                        "SELECT warn_number, expires_at FROM warn_logs WHERE user_id=$1 AND is_active AND expires_at IS NOT NULL", uid)
        if left is not None and left < 2 and not await is_banned(uid):
            await unmute_everywhere(uid)
        k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
        extra = f"Снят варн {r['warn_number']} • Осталось: {left}/{MAX_WARNS}\n"
        if nxt:
            extra += f"Следующий таймер: {nxt['warn_number']} — до {fmt_dt(nxt['expires_at'])}\n"
        await log_action("Варн истёк (7 суток)", B().id, uid, k and k["username"], k and k["full_name"], None, number, 0, None,
                         extra=extra, bot_label="DuoSup (таймер 7 суток)")
        text = f"{e(20)}Ваш варн <b>{r['warn_number']}</b> истёк и снят (прошло 7 суток). Осталось варнов: {left}/{MAX_WARNS}."
        if nxt:
            text += f"\nСледующий варн {nxt['warn_number']} снимется {fmt_dt(nxt['expires_at'])}."
        await dm(uid, text)


async def warns_expiry_loop() -> None:
    await asyncio.sleep(25)
    while True:
        try:
            await expire_warns_once()
        except Exception:
            LOG.exception("warns expiry failed")
        await asyncio.sleep(300)


# ===================== RICH-БЛОКИ: кнопка Roblox внутри текста =====================
def rt_emoji(n: int, alt: str) -> dict:
    return {"type": "custom_emoji", "custom_emoji_id": PREMIUM_EMOJI[n], "alternative_text": alt}


def rt_user(uid: int, username: str | None, full_name: str | None) -> dict:
    if username:
        return {"type": "url", "text": f"@{username}", "url": f"https://t.me/{username}"}
    return {"type": "url", "text": full_name or str(uid), "url": f"tg://user?id={uid}"}


async def send_rich_blocks(chat_id: int, blocks: list, thread_id: int | None = None, reply_to: int | None = None,
                           markup=None) -> int | None:
    payload: dict = {"chat_id": chat_id, "rich_message": {"blocks": blocks, "skip_entity_detection": True}}
    if thread_id:
        payload["message_thread_id"] = thread_id
    if reply_to:
        payload["reply_parameters"] = {"message_id": reply_to}
    if markup is not None:
        payload["reply_markup"] = markup.model_dump(exclude_none=True)
    data = await _tg_call("sendRichMessage", payload)
    result = data.get("result")
    return result.get("message_id") if isinstance(result, dict) else None


async def edit_rich_blocks(chat_id: int, message_id: int, blocks: list, markup=None) -> None:
    payload: dict = {"chat_id": chat_id, "message_id": message_id,
                     "rich_message": {"blocks": blocks, "skip_entity_detection": True}}
    if markup is not None:
        payload["reply_markup"] = markup.model_dump(exclude_none=True)
    await _tg_call("editMessageText", payload)


def rt_icon(icon_id: str | None, alt: str):
    """Premium Emoji внутри Rich-текста; без id — обычный эмодзи."""
    if not icon_id:
        return alt
    return {"type": "custom_emoji", "custom_emoji_id": icon_id, "alternative_text": alt}


async def app_blocks(app) -> list:
    """Заявка любого вида (ивент, морской ивент, рейд, триал, трейд) блоками:
    кнопка «Перейти в Roblox» — внутри текста, сразу под автором."""
    from urllib.parse import quote
    p = json_payload(app["payload"])
    uid = app["user_id"]
    kind = app["kind"]
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
    urow = await user_row(uid)
    username, full_name = (k and k["username"]), (k and k["full_name"])
    plain_author = f"@{username}" if username else (full_name or str(uid))
    if kind in ("sea", "event"):
        icon_n = (SEA_EVENTS if kind == "sea" else EVENTS).get(p.get("event"), ("", 49))[1] or 49
        title = p.get("event_name", "")
    else:
        icon_n, title = {"raid": (69, "Рейд"), "trial": (71, "Триал"), "trade": (48, "Трейд")}[kind]
    sep = html.unescape(SEP)
    blocks: list = []
    if kind == "trade" and p.get("photo"):  # картинка трейда сверху, текст ниже
        blocks.append({"type": "photo", "photo": {"type": "photo", "media": p["photo"]}})
    blocks += [
        {"type": "heading", "text": [rt_emoji(icon_n, "🔹"), " ", title], "size": 2},
        {"type": "paragraph", "text": ["Номер заявки: ", {"type": "bold", "text": num(app["id"])}]},
        {"type": "paragraph", "text": sep},
        {"type": "paragraph", "text": [rt_emoji(44, "👤"), " Заявка от ", rt_user(uid, username, full_name)]},
    ]
    nick = urow and urow["roblox_username"]
    if nick:
        blocks.append({"type": "buttons", "align": "left", "buttons": [
            {"text": [{"type": "custom_emoji", "custom_emoji_id": ROBLOX_ICON, "alternative_text": "↗️"}, " Перейти в Roblox"],
             "url": f"https://www.roblox.com/user.aspx?username={quote(nick)}"}]})
    if kind == "sea" and p.get("count"):
        blocks.append({"type": "paragraph", "text": ["Кол-во участников: ", {"type": "bold", "text": str(p["count"])}]})
    elif kind == "raid" and p.get("fruit") in RAID_FRUITS:
        icons = await fruit_icons()
        fruit = RAID_FRUITS[p["fruit"]]
        skills = p.get("skills", [])
        price = sum(fruit[1].get(x, 0) for x in skills)
        blocks.append({"type": "paragraph", "text": [rt_icon(icons.get(p["fruit"]), "🍎"), " ", {"type": "bold", "text": "Фрукт:"}, f" {fruit[0]}"]})
        blocks.append({"type": "paragraph", "text": [rt_emoji(59, "⚡"), " ", {"type": "bold", "text": "Навыки:"}, f" {' • '.join(skills)}"]})
        blocks.append({"type": "paragraph", "text": [rt_emoji(68, "💰"), " ", {"type": "bold", "text": "Баланс:"},
                                                     f" {thousands(p.get('balance', 0))} • ", {"type": "bold", "text": "Нужно:"}, f" {thousands(price)}"]})
        if p["fruit"] in CHIP_FRUITS:
            blocks.append({"type": "paragraph", "text": [rt_emoji(70, "🔹"), " ", {"type": "bold", "text": "Чип:"}, " да" if p.get("chip") else " нет"]})
    elif kind == "trial":
        icons = await race_icons()
        blocks.append({"type": "paragraph", "text": [rt_icon(icons.get(p.get("race")), "🧬"), " ", {"type": "bold", "text": "Раса:"}, f" {p.get('race_name', '')}"]})
    elif kind == "trade":
        icons = await trade_icons()

        def trade_list(items: list) -> dict:
            return {"type": "list", "items": [{"blocks": [{"type": "paragraph", "text": [
                rt_icon(trade_icon(icons, it["c"], it["id"]), "▫️"), " ", trade_label(it["c"], it["n"])]}]} for it in items]}

        if "give" in p:
            blocks.append({"type": "paragraph", "text": {"type": "bold", "text": "Отдаёт:"}})
            blocks.append(trade_list(p.get("give", [])))
            blocks.append({"type": "paragraph", "text": {"type": "bold", "text": "Хочет взамен:"}})
            blocks.append(trade_list(p.get("want", [])))
        elif p.get("items"):  # старые трейды (до 3.16.1): один список
            blocks.append({"type": "paragraph", "text": {"type": "bold", "text": "Предметы:"}})
            blocks.append(trade_list(p["items"]))
        elif p.get("text"):
            blocks.append({"type": "paragraph", "text": p["text"]})
    if p.get("comment"):
        lines = [ln for ln in str(p["comment"]).split("\n") if ln.strip()]
        blocks.append({"type": "paragraph", "text": "🗣️ Комментарий:"})
        blocks.append({"type": "blockquote", "blocks": [{"type": "paragraph", "text": ln} for ln in lines],
                       "credit": f"Автор: {plain_author}"})
    blocks.append({"type": "paragraph", "text": sep})
    if kind != "trade":  # у трейдов нет помощников
        blocks.append({"type": "paragraph", "text": {"type": "bold", "text": "Помощники:"}})
        helpers = p.get("helpers", [])
        if helpers:
            items = []
            for h in helpers:
                kh = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", h)
                items.append({"blocks": [{"type": "paragraph", "text": rt_user(h, kh and kh["username"], kh and kh["full_name"])}]})
            blocks.append({"type": "list", "items": items})
        else:
            blocks.append({"type": "paragraph", "text": {"type": "italic", "text": "пока никого"}})
        blocks.append({"type": "paragraph", "text": sep})
    closed = app["status"] == "closed"
    blocks.append({"type": "paragraph", "text": [rt_emoji(20 if closed else 62, "✅" if closed else "🟢"), " ",
                                                {"type": "bold", "text": "Заявка завершена" if closed else "Заявка активна"}]})
    return blocks


# ===================== ПРАВИЛА: Rich-сообщение копируется как есть =====================
def rich_blocks_of(msg: Message) -> list | None:
    """Rich-сообщение от пользователя приходит не как text, а в поле rich_message (блоки)."""
    raw = getattr(msg, "rich_message", None)
    if raw is None:
        raw = (getattr(msg, "model_extra", None) or {}).get("rich_message")
    if raw is None:
        return None
    data = raw.model_dump(mode="json", exclude_none=True) if hasattr(raw, "model_dump") else raw
    blocks = data.get("blocks") if isinstance(data, dict) else None
    return blocks or None


_MEDIA_BLOCKS = {"photo", "video", "animation", "audio", "voice_note"}


def rich_to_input(block):
    """Полученные блоки (RichBlock) -> блоки для отправки (InputRichBlock): медиа становится file_id, всё остальное как есть."""
    if isinstance(block, list):
        return [rich_to_input(b) for b in block]
    if not isinstance(block, dict):
        return block
    kind = block.get("type")
    out = {}
    for key, value in block.items():
        if kind in _MEDIA_BLOCKS and key == kind:
            if isinstance(value, list) and value:
                file_id = value[-1].get("file_id")  # у фото берём самый большой размер
            else:
                file_id = value.get("file_id") if isinstance(value, dict) else None
            out[key] = {"type": kind, "media": file_id}
        elif key == "blocks":
            out[key] = rich_to_input(value)
        elif key == "items" and kind == "list":
            out[key] = [{kk: (rich_to_input(vv) if kk == "blocks" else vv) for kk, vv in item.items() if kk != "label"}
                        for item in value]
        else:
            out[key] = value
    return out


def rules_input_blocks(version: str, blocks: list) -> list:
    """Правила как прислал создатель + версия «V…» заголовком 4-го уровня сразу после первого заголовка."""
    converted = rich_to_input(blocks)
    version_block = {"type": "heading", "text": f"V{version}", "size": 4}
    for i, b in enumerate(converted):
        if isinstance(b, dict) and b.get("type") == "heading":
            return converted[:i + 1] + [version_block] + converted[i + 1:]
    return [version_block] + converted


async def publish_rules_blocks(version: str, blocks: list, src: tuple | None) -> bool:
    """Правила одним Rich-сообщением в тему «Правила»; прежнее сообщение убирается."""
    chat_id = await main_chat()
    if not chat_id:
        return False
    raw = await get_config("rules_msg_ids")
    try:
        old_ids = [int(x) for x in json.loads(raw)] if raw else []
    except ValueError:
        old_ids = []
    legacy = await get_config("rules_msg_id")
    if not old_ids and legacy:
        old_ids = [int(legacy)]
    mid = None
    try:
        mid = await send_rich_blocks(chat_id, rules_input_blocks(version, blocks), thread(TOPICS["rules"]))
    except Exception as exc:
        LOG.warning("rules: блоки не отправились (%s)", exc)
        if src:  # запасной путь: копия сообщения создателя без версии
            try:
                copied = await B().copy_message(chat_id, src[0], src[1], message_thread_id=thread(TOPICS["rules"]))
                mid = copied.message_id
            except Exception:
                LOG.exception("rules: copy_message тоже не удался")
    if not mid:
        return False
    for old in old_ids:
        try:
            await B().delete_message(chat_id, old)
        except Exception:
            pass
    await set_config("rules_msg_ids", json.dumps([mid]))
    await set_config("rules_msg_id", mid)
    await set_config("rules_mode", "blocks")
    url = msg_url(chat_id, mid)
    try:
        await B().send_message(chat_id, R(f"{e(26)} <b>Правила обновлены</b> (версия {esc(version)})\nОзнакомьтесь с изменениями."),
                               message_thread_id=thread(TOPICS["announce"]),
                               reply_markup=kb([btn("({26}) Открыть правила", url=url)]) if url else None)
    except Exception:
        LOG.exception("rules announce failed")
    return True


@dp.message(RulesSt.text, F.func(lambda m: rich_blocks_of(m) is not None))
async def setrules_rich(msg: Message, state: FSMContext):
    blocks = rich_blocks_of(msg)
    await state.clear()
    version = str(1 + int(await pool().fetchval("SELECT COUNT(*) FROM rules") or 0))
    await pool().execute("INSERT INTO rules (version, rule_text, created_at, is_html, blocks) VALUES ($1,$2,$3,FALSE,$4)",
                         version, "Правила опубликованы в теме «Правила» (Rich-сообщение).", now_ts(),
                         json.dumps(blocks, ensure_ascii=False))
    ok = await publish_rules_blocks(version, blocks, (msg.chat.id, msg.message_id))
    await reply(msg, f"({{20}})Правила обновлены (версия {version}), опубликованы Rich-сообщением." if ok else
                     "({8})Правила сохранены, но опубликовать в теме не удалось. Проверьте права бота в теме «Правила» и логи.")


@dp.message(RulesSt.text, F.func(lambda m: not (m.text or "").startswith("/")))
async def setrules_copy(msg: Message, state: FSMContext):
    """Всё остальное (в т.ч. Rich-сообщение, которое библиотека не разобрала на блоки): копируется как есть, цельным сообщением."""
    chat_id = await main_chat()
    if not chat_id:
        await reply(msg, "({8})Основной чат ещё не привязан (/link_hublox).")
        return
    try:
        copied = await B().copy_message(chat_id, msg.chat.id, msg.message_id, message_thread_id=thread(TOPICS["rules"]))
    except Exception as exc:
        await reply(msg, f"({{14}})Не удалось скопировать сообщение в тему «Правила»: <code>{esc(exc)}</code>")
        return
    await state.clear()
    version = str(1 + int(await pool().fetchval("SELECT COUNT(*) FROM rules") or 0))
    await pool().execute("INSERT INTO rules (version, rule_text, created_at, is_html) VALUES ($1,$2,$3,FALSE)",
                         version, "Правила опубликованы в теме «Правила» (копия вашего сообщения).", now_ts())
    raw = await get_config("rules_msg_ids")
    try:
        old_ids = [int(x) for x in json.loads(raw)] if raw else []
    except ValueError:
        old_ids = []
    for old in old_ids:
        try:
            await B().delete_message(chat_id, old)
        except Exception:
            pass
    await set_config("rules_msg_ids", json.dumps([copied.message_id]))
    await set_config("rules_msg_id", copied.message_id)
    await set_config("rules_mode", "copy")
    url = msg_url(chat_id, copied.message_id)
    try:
        await B().send_message(chat_id, R(f"{e(26)} <b>Правила обновлены</b> (версия {esc(version)})\nОзнакомьтесь с изменениями."),
                               message_thread_id=thread(TOPICS["announce"]),
                               reply_markup=kb([btn("({26}) Открыть правила", url=url)]) if url else None)
    except Exception:
        LOG.exception("rules announce failed")
    await reply(msg, f"({{20}})Правила обновлены (версия {version}): опубликованы одним сообщением ровно как вы прислали.")




# ================================ ЗАПУСК ================================
# ====================== WIKI MINI APP (сайт-приложение в Telegram) ======================
# Сервер работает в этом же процессе. Нужны переменные Railway: WEBAPP_URL (https-адрес сервиса) и PORT (Railway ставит сам).
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
# Telegram принимает только https-ссылки: если в переменной написан голый домен, добавляем https://
if WEBAPP_URL and not WEBAPP_URL.startswith(("http://", "https://")):
    WEBAPP_URL = "https://" + WEBAPP_URL
WEBAPP_PORT = int(os.getenv("PORT", "8080") or 8080)
WEBAPP_HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wiki_app.html")
WEBAPP_FIELDS = ("category", "description", "obtain", "stats", "notes")


WIKI_RARITY_KEYS = {"mythical", "permanent", "legendary", "rare", "uncommon", "common"}


def webapp_user(init_data: str) -> dict | None:
    """Проверка подписи Telegram (initData) — так сервер знает, кто открыл приложение."""
    import hmac
    import hashlib
    from urllib.parse import parse_qsl
    data = dict(parse_qsl(init_data or "", keep_blank_values=True))
    got = data.pop("hash", None)
    if not got or not BOT_TOKEN:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
        return None
    if now_ts() - int(data.get("auth_date", "0") or 0) > 86400:
        return None
    try:
        return json.loads(data.get("user", "{}"))
    except ValueError:
        return None


async def webapp_auth(request) -> tuple[int, bool]:
    from aiohttp import web
    user = webapp_user(request.headers.get("X-Init-Data") or request.query.get("d", ""))
    if not user or "id" not in user:
        raise web.HTTPForbidden(text="auth")
    uid = int(user["id"])
    if not (await wiki_index())["on"] and uid != CREATOR_ID:
        raise web.HTTPForbidden(text="off")
    return uid, wiki_can_edit(uid)


WEBAPP_LAYOUT_DEFAULT = {"order": ["description", "obtain", "stats", "notes", "skills"], "hide": [],
                         "hero": True, "thumbs": True, "listphoto": True}
_media_cache: dict[str, tuple[bytes, str]] = {}  # file_id -> (байты, тип): чтобы не качать из Telegram каждый раз


async def wiki_cat_icons() -> dict:
    """Иконки категорий (эмодзи), задаёт редактор в приложении."""
    try:
        return {str(k): str(v)[:8] for k, v in json.loads(await get_config("wiki_cat_icons") or "{}").items()}
    except ValueError:
        return {}


async def wiki_custom_cats() -> list:
    """Категории, созданные через приложение (хранятся в config)."""
    try:
        return [str(x) for x in json.loads(await get_config("wiki_cats") or "[]")]
    except ValueError:
        return []


def wiki_mutations(title: str, aliases: list) -> list:
    """Мутации предмета = скины, в названии которых есть слово-название фрукта (ArcsteelMagnet -> Magnet)."""
    keys = {title.lower(), title.split()[0].lower(), *(a.lower() for a in aliases)}
    hint = {"dragon": "dracon"}
    out = []
    for stem, name in TRADE_SKINS:
        words = [w.lower() for w in re.findall(r"[A-Z][a-z]*|\d+", stem)]
        if any(k in words or hint.get(k) in words for k in keys):
            out.append({"id": stem, "n": name})
    return out


def wiki_skin_file(name: str):
    """Файл картинки скина: trade_assets/skins/<Имя>.png (регистр не важен)."""
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    base = os.path.dirname(os.path.abspath(__file__))
    for sub_dir in ("trade_assets/skins", "trade_assets/skin", "skins", "skin"):
        d = os.path.join(base, *sub_dir.split("/"))
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if fn.lower() in (name.lower() + ".png", name.lower() + ".webp"):
                    return os.path.join(d, fn)
    return None


def wiki_thumb_id(r):
    photos = json.loads(r["photos"] or "[]")
    if photos:
        return photos[0]
    for m in json.loads(r["videos"] or "[]"):
        if isinstance(m, dict) and m.get("t") == "image" and m.get("id"):
            return m["id"]
    return None


async def webapp_layout() -> dict:
    try:
        return {**WEBAPP_LAYOUT_DEFAULT, **json.loads(await get_config("wiki_layout") or "{}")}
    except ValueError:
        return dict(WEBAPP_LAYOUT_DEFAULT)


_thumb_cache: dict[str, tuple[bytes, str]] = {}
_thumb_busy: set[str] = set()


async def media_fetch(fid: str) -> tuple[bytes, str]:
    """Оригинал файла из Telegram, с кэшем в памяти (чтобы не качать второй раз)."""
    if fid in _media_cache:
        return _media_cache[fid]
    try:
        f = await B().get_file(fid)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as sess:
            async with sess.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{f.file_path}") as resp:
                body = await resp.read()
    except Exception:
        raise web.HTTPNotFound()
    ctype = {"mp4": "video/mp4", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
             "webp": "image/webp", "gif": "image/gif"}.get(f.file_path.rsplit(".", 1)[-1].lower(), "application/octet-stream")
    if sum(len(v[0]) for v in _media_cache.values()) > 60_000_000:  # кэш оригиналов до ~60 МБ
        _media_cache.clear()
    _media_cache[fid] = (body, ctype)
    return body, ctype


def make_thumb(body: bytes, ctype: str) -> tuple[bytes, str]:
    """Картинка -> WebP до 640px, прозрачность сохраняется. Видео и GIF отдаём как есть."""
    if not ctype.startswith("image/") or ctype == "image/gif":
        return body, ctype
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(body))
        im.thumbnail((640, 640))
        buf = io.BytesIO()
        if im.mode in ("RGBA", "LA") or "transparency" in im.info:
            im.convert("RGBA").save(buf, "WEBP", quality=88, method=4)
        else:
            im.convert("RGB").save(buf, "WEBP", quality=85, method=4)
        return buf.getvalue(), "image/webp"
    except Exception:
        return body, ctype


async def prewarm_thumbs(fids: list) -> None:
    """Фоном подгружает миниатюры всех предметов, чтобы список и карточки открывались сразу."""
    sem = asyncio.Semaphore(4)

    async def one(fid: str) -> None:
        if fid in _thumb_cache or fid in _thumb_busy:
            return
        _thumb_busy.add(fid)
        try:
            async with sem:
                body, ctype = await media_fetch(fid)
                _thumb_cache[fid] = await asyncio.to_thread(make_thumb, body, ctype)
        except Exception:
            pass
        finally:
            _thumb_busy.discard(fid)

    await asyncio.gather(*(one(f) for f in fids))


def webapp_routes():
    from aiohttp import web

    async def index(request):
        if not os.path.exists(WEBAPP_HTML):
            return web.Response(text="wiki_app.html не найден рядом с app.py", status=500)
        return web.FileResponse(WEBAPP_HTML, headers={"Cache-Control": "no-cache"})

    async def api_list(request):
        uid, can = await webapp_auth(request)
        rows = await pool().fetch("SELECT id, title, category, aliases, photos, videos, rarity, price FROM wiki_entries ORDER BY title")
        items = [{"id": r["id"], "t": r["title"], "c": r["category"], "a": json.loads(r["aliases"] or "[]"),
                  "p": wiki_thumb_id(r), "r": r["rarity"], "pr": r["price"]} for r in rows]
        asyncio.create_task(prewarm_thumbs([i["p"] for i in items if i["p"]]))
        custom = await wiki_custom_cats()
        cats = WIKI_CATEGORIES + [c for c in custom if c not in WIKI_CATEGORIES]
        return web.json_response({"edit": can, "cats": cats, "custom": custom, "caticons": await wiki_cat_icons(), "items": items, "layout": await webapp_layout()})

    async def api_caticons(request):
        uid, can = await webapp_auth(request)
        if not can:
            raise web.HTTPForbidden(text="rights")
        icons = (await request.json()).get("icons", {})
        clean = {str(k)[:30]: str(v).strip()[:8] for k, v in icons.items() if str(v).strip()}
        await set_config("wiki_cat_icons", json.dumps(clean, ensure_ascii=False))
        return web.json_response({"ok": True})

    async def api_cat(request):
        # создать категорию (только создатель и редакторы вики)
        uid, can = await webapp_auth(request)
        if not can:
            raise web.HTTPForbidden(text="rights")
        name = str((await request.json()).get("name", "")).strip()
        if not (2 <= len(name) <= 30):
            return web.json_response({"error": "Название от 2 до 30 символов"}, status=400)
        custom = await wiki_custom_cats()
        if name.lower() in {c.lower() for c in WIKI_CATEGORIES + custom}:
            return web.json_response({"error": "Такая категория уже есть"}, status=400)
        custom.append(name)
        await set_config("wiki_cats", json.dumps(custom, ensure_ascii=False))
        return web.json_response({"ok": True})

    async def api_layout(request):
        uid, can = await webapp_auth(request)
        if not can:
            raise web.HTTPForbidden(text="rights")
        d = await request.json()
        lay = dict(WEBAPP_LAYOUT_DEFAULT)
        order = [k for k in d.get("order", []) if k in WEBAPP_LAYOUT_DEFAULT["order"]]
        lay["order"] = order + [k for k in WEBAPP_LAYOUT_DEFAULT["order"] if k not in order]
        lay["hide"] = [k for k in d.get("hide", []) if k in WEBAPP_LAYOUT_DEFAULT["order"]]
        for k in ("hero", "thumbs", "listphoto"):
            lay[k] = bool(d.get(k, True))
        await set_config("wiki_layout", json.dumps(lay))
        return web.json_response({"ok": True})

    async def api_entry(request):
        uid, can = await webapp_auth(request)
        r = await pool().fetchrow("SELECT * FROM wiki_entries WHERE id=$1", int(request.match_info["id"]))
        if not r:
            raise web.HTTPNotFound()
        skills = [{"label": k.get("label", ""), "text": k.get("text", ""), "form": int(k.get("form", 1)),
                   "media": [m for m in k.get("media", []) if isinstance(m, dict) and m.get("id")]}
                  for k in json.loads(r["skills"] or "[]")]
        return web.json_response({
            "id": r["id"], "title": r["title"], "category": r["category"],
            "aliases": ", ".join(json.loads(r["aliases"] or "[]")),
            "rarity": r["rarity"], "price": r["price"], "frag": r["frag"], "mut": wiki_mutations(r["title"], json.loads(r["aliases"] or "[]")),
            **{f: r[f] for f in ("description", "obtain", "stats", "notes")},
            "media": [{"t": t, "id": i} for t, i in wiki_media_of(r)], "skills": skills, "edit": can})

    async def api_save(request):
        uid, can = await webapp_auth(request)
        if not can:
            raise web.HTTPForbidden(text="rights")
        d = await request.json()
        title = str(d.get("title", "")).strip()[:80]
        if not title:
            return web.json_response({"error": "Название не может быть пустым"}, status=400)
        norm = wiki_norm(title)
        eid = d.get("id")
        taken = await pool().fetchval("SELECT id FROM wiki_entries WHERE norm=$1 AND id<>$2", norm, eid or 0)
        if taken:
            return web.json_response({"error": "Запись с таким названием уже есть"}, status=400)
        vals = {f: str(d.get(f, ""))[:4000].strip() for f in WEBAPP_FIELDS}
        vals["category"] = vals["category"][:30] or "Другое"
        rar = str(d.get("rarity", ""))
        rar = rar if rar in WIKI_RARITY_KEYS else ""
        aliases = json.dumps(wiki_split_aliases(str(d.get("aliases", ""))), ensure_ascii=False)
        if eid:
            await pool().execute(
                "UPDATE wiki_entries SET title=$1, norm=$2, aliases=$3, category=$4, description=$5, obtain=$6, "
                "stats=$7, notes=$8, updated_at=$9 WHERE id=$10", title, norm, aliases, vals["category"],
                vals["description"], vals["obtain"], vals["stats"], vals["notes"], now_ts(), int(eid))
        else:
            eid = await pool().fetchval(
                "INSERT INTO wiki_entries (title, norm, aliases, category, description, obtain, stats, notes, updated_at) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING id", title, norm, aliases, vals["category"],
                vals["description"], vals["obtain"], vals["stats"], vals["notes"], now_ts())
        price = re.sub(r"\D", "", str(d.get("price", "")))[:9]  # только цифры, в долларах
        frag = re.sub(r"\D", "", str(d.get("frag", "")))[:9]  # фрагменты (f)
        await pool().execute("UPDATE wiki_entries SET rarity=$1, price=$2, frag=$3 WHERE id=$4", rar, price, frag, int(eid))
        wiki_dirty()
        LOG.info("wiki app: запись %s сохранил %s", eid, uid)
        return web.json_response({"ok": True, "id": eid})

    async def api_media(request):
        await webapp_auth(request)
        body, ctype = await media_fetch(request.match_info["fid"])
        return web.Response(body=body, content_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    async def api_skin(request):
        await webapp_auth(request)
        path = wiki_skin_file(request.match_info["name"])
        if not path:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    async def api_thumb(request):
        # уменьшенная копия (до 640px, WebP с прозрачностью): грузится быстро, в списке и на карточке
        await webapp_auth(request)
        fid = request.match_info["fid"]
        if fid not in _thumb_cache:
            body, ctype = await media_fetch(fid)
            if len(_thumb_cache) > 400:
                _thumb_cache.clear()
            _thumb_cache[fid] = await asyncio.to_thread(make_thumb, body, ctype)
        body, ctype = _thumb_cache[fid]
        return web.Response(body=body, content_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    app = web.Application(client_max_size=1_000_000)
    app.add_routes([web.get("/", index), web.get("/api/list", api_list), web.get("/api/entry/{id}", api_entry),
                    web.post("/api/save", api_save), web.post("/api/layout", api_layout), web.get("/api/media/{fid}", api_media), web.get("/api/thumb/{fid}", api_thumb), web.post("/api/cat", api_cat), web.post("/api/caticons", api_caticons), web.get("/api/skin/{name}", api_skin)])
    return app


async def webapp_start():
    """Запускает сервер Mini App (только если задан WEBAPP_URL)."""
    await pool().execute("ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS rarity TEXT NOT NULL DEFAULT ''")
    await pool().execute("ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS price TEXT NOT NULL DEFAULT ''")
    await pool().execute("ALTER TABLE wiki_entries ADD COLUMN IF NOT EXISTS frag TEXT NOT NULL DEFAULT ''")
    if not WEBAPP_URL:
        LOG.info("WEBAPP_URL не задан — Wiki Mini App выключено")
        return None
    from aiohttp import web
    runner = web.AppRunner(webapp_routes())
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", WEBAPP_PORT).start()
    try:  # кнопка «Вики» в левом нижнем углу чата — открывает приложение в один тап, без сообщения
        await B().set_chat_menu_button(menu_button=MenuButtonWebApp(text="Вики", web_app=WebAppInfo(url=WEBAPP_URL)))
    except Exception as exc:
        LOG.warning("не удалось поставить кнопку «Вики» в меню: %s", exc)
    LOG.info("Wiki Mini App: %s (порт %s)", WEBAPP_URL, WEBAPP_PORT)
    return runner


def wiki_app_markup() -> InlineKeyboardMarkup | None:
    if not WEBAPP_URL:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📖 Открыть Wiki", web_app=WebAppInfo(url=WEBAPP_URL))]])



# ====================== МИНИ-ИГРЫ: гача, PvP, комбо, крафт, достижения, магазин ======================
# Все данные (фрукты, мечи, оружия, стили, крафты, дропы, достижения, цены) — в game_data.py.
GAME_KINDS = {"fruit": "Фрукты", "sword": "Мечи", "weapon": "Оружия", "style": "Стили боя", "title": "Титулы"}
GAME_KIND_ONE = {"fruit": "фрукт", "sword": "меч", "weapon": "оружие", "style": "стиль боя", "title": "титул",
                 "item": "предмет"}
GAME_DEFAULT_ICON = {"fruit": "🍎", "sword": "🗡", "weapon": "🔫", "style": "🥋", "title": "🏷", "item": "❤️"}
GAME_NAME_MAP = {
    "fruit": dict(GD.FRUIT_NAMES), "sword": {k: n for k, n, _ in GD.SWORDS},
    "weapon": {k: n for k, n, _ in GD.WEAPONS}, "style": {k: n for k, n, _ in GD.STYLES},
    "title": dict(GD.TITLE_NAMES), "item": dict(GD.ITEMS),
}
GAME_POWER = {"sword": {k: p for k, _, p in GD.SWORDS}, "weapon": {k: p for k, _, p in GD.WEAPONS},
              "style": {k: p for k, _, p in GD.STYLES}}
GAME_ICON_PREFIX = {"sword": "sw_", "weapon": "wp_", "style": "st_"}
GAME_TOTAL = {"fruit": len(GD.FRUITS), "sword": len(GD.SWORDS) - 1, "weapon": len(GD.WEAPONS),
              "style": len(GD.STYLES), "title": len(GD.TITLES)}

GI = {  # Premium Emoji кнопок и текстов мини-игр
    "gacha": "5275991341698947709", "pvp": "5393115417688447946", "combo": "5393115417688447946",
    "inv": "5276436798527021361", "craft": "5341715473882955310", "ach": "5350488305362315240",
    "info": "5334544901428229844", "edit": "5879841310902324730", "fruit": "5445035537868040673",
    "style": "5393068778638580604", "sword": "5393604996715552577", "weapon": "5393280924253197443",
    "stats": "5390921123191890756", "ready": "5825794181183836432",
}
GI_FALLBACK = {"gacha": "🎰", "pvp": "🗡", "combo": "🎮", "inv": "🎒", "craft": "🛠", "ach": "🏆", "info": "ℹ️",
               "edit": "✏️", "fruit": "▫️", "style": "◽️", "sword": "🗡", "weapon": "🔫", "stats": "📊", "ready": "✅"}
SLOT_GI = {"style": "style", "fruit": "fruit", "sword": "sword", "weapon": "weapon"}
SLOT_LABEL = {"style": "Стиль боя", "fruit": "Фрукт", "sword": "Меч", "weapon": "Оружие"}
SIDES = {"pirate": ("🟥", "Пират", "Bounty", "bounty"), "marine": ("🟦", "Моряк", "Honor", "honor")}


def gi(key: str) -> str:
    return custom_emoji_html(GI[key], GI_FALLBACK[key])


def gbtn(text: str, cb: str | None = None, icon: str | None = None, style: str | None = None, url: str | None = None):
    return btn(text, cb, url=url, icon_id=GI.get(icon) if icon else None, style=style)


def game_item_name(kind: str, key: str) -> str:
    return GAME_NAME_MAP.get(kind, {}).get(key, key)


def game_icon_id(icons: dict, kind: str, key: str, perm: bool = False) -> str | None:
    if kind == "fruit":
        if perm:
            pk = "dragon" if key in DRAGON_PHYS_IDS else key
            return icons.get("perm_" + pk) or icons.get(key)
        return icons.get(key)
    return icons.get(GAME_ICON_PREFIX.get(kind, "?") + key)


def game_em(icons: dict, kind: str, key: str, perm: bool = False) -> str:
    """Эмодзи предмета: Premium из /addemoji (или вшитое в код), иначе обычное."""
    icon = game_icon_id(icons, kind, key, perm)
    return custom_emoji_html(icon, GAME_DEFAULT_ICON.get(kind, "▫️")) if icon else GAME_DEFAULT_ICON.get(kind, "▫️")


def g_left(sec: int) -> str:
    sec = max(0, int(sec))
    h, m = sec // 3600, (sec % 3600) // 60
    return f"{h} ч {m} мин" if h else f"{m} мин {sec % 60} с"


async def gshow(cb: CallbackQuery, text: str, markup=None) -> None:
    """Показ экрана мини-игр: правка сообщения, а если не вышло (например, это было Rich-сообщение) — новое."""
    try:
        await cb.message.edit_text(R(text), reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            try:
                await cb.message.answer(R(text), reply_markup=markup)
                await _delete_quiet(cb.message)
            except Exception:
                LOG.exception("gshow failed")
    try:
        await cb.answer()
    except Exception:
        pass


async def gshow_article(cb: CallbackQuery, rich_html: str, text: str, markup=None) -> None:
    """Экран «статьёй» (Rich-сообщение с заголовками); запасной вариант — обычный текст."""
    try:
        await edit_rich(cb.message.chat.id, cb.message.message_id, R(rich_html), {}, markup)
        try:
            await cb.answer()
        except Exception:
            pass
    except Exception as exc:
        if "not modified" in str(exc).lower():
            try:
                await cb.answer()
            except Exception:
                pass
            return
        await gshow(cb, text, markup)


# ---------------------------- база ----------------------------
async def game_init() -> None:
    for q in (
        """CREATE TABLE IF NOT EXISTS game_players (user_id BIGINT PRIMARY KEY, last_pull BIGINT NOT NULL DEFAULT 0,
           pity INT NOT NULL DEFAULT 0, side TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
           combo TEXT NOT NULL DEFAULT '{}')""",
        "ALTER TABLE game_players ADD COLUMN IF NOT EXISTS bounty BIGINT NOT NULL DEFAULT 2500000",
        "ALTER TABLE game_players ADD COLUMN IF NOT EXISTS honor BIGINT NOT NULL DEFAULT 2500000",
        "ALTER TABLE game_players ADD COLUMN IF NOT EXISTS stat TEXT NOT NULL DEFAULT 'fruit'",
        "ALTER TABLE game_players ADD COLUMN IF NOT EXISTS streak INT NOT NULL DEFAULT 0",
        """CREATE TABLE IF NOT EXISTS game_items (user_id BIGINT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL,
           got_at BIGINT NOT NULL, PRIMARY KEY (user_id, kind, key))""",
        "ALTER TABLE game_items ADD COLUMN IF NOT EXISTS perm BOOL NOT NULL DEFAULT FALSE",
        """CREATE TABLE IF NOT EXISTS game_counters (user_id BIGINT NOT NULL, name TEXT NOT NULL,
           value BIGINT NOT NULL DEFAULT 0, PRIMARY KEY (user_id, name))""",
        """CREATE TABLE IF NOT EXISTS game_ach (user_id BIGINT NOT NULL, key TEXT NOT NULL, done_at BIGINT NOT NULL,
           PRIMARY KEY (user_id, key))""",
        """CREATE TABLE IF NOT EXISTS game_mastery (user_id BIGINT NOT NULL, style TEXT NOT NULL,
           mastery INT NOT NULL DEFAULT 0, PRIMARY KEY (user_id, style))""",
        """CREATE TABLE IF NOT EXISTS game_mast (user_id BIGINT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL,
           mastery INT NOT NULL DEFAULT 0, PRIMARY KEY (user_id, kind, key))""",
        """CREATE TABLE IF NOT EXISTS game_discovered (what TEXT PRIMARY KEY, user_id BIGINT NOT NULL, at BIGINT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS game_pvp_cd (a BIGINT NOT NULL, b BIGINT NOT NULL, points INT NOT NULL DEFAULT 0,
           last BIGINT NOT NULL DEFAULT 0, PRIMARY KEY (a, b))""",
        "CREATE TABLE IF NOT EXISTS game_app_done (app_id BIGINT PRIMARY KEY, at BIGINT NOT NULL)",
        """CREATE TABLE IF NOT EXISTS game_orders (id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, item TEXT NOT NULL,
           amount_nano BIGINT NOT NULL, code TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'pending',
           created_at BIGINT NOT NULL, paid_at BIGINT, tx_hash TEXT)""",
        "CREATE TABLE IF NOT EXISTS game_tx_used (hash TEXT PRIMARY KEY, order_id BIGINT, at BIGINT NOT NULL)",
        # переносим старое мастери стилей и переименованный стиль Water Karate -> Sharkman Karate
        "INSERT INTO game_mast (user_id, kind, key, mastery) SELECT user_id, 'style', style, mastery FROM game_mastery "
        "ON CONFLICT DO NOTHING",
        "UPDATE game_items SET key='sharkman_karate' WHERE kind='style' AND key='water_karate'",
        "UPDATE game_mast SET key='sharkman_karate' WHERE kind='style' AND key='water_karate'",
        "UPDATE game_items SET key='long_sword' WHERE kind='sword' AND key='longsword'",
    ):
        try:
            await pool().execute(q)
        except Exception:
            LOG.exception("game_init: %s", q[:60])


_game_ready: set[int] = set()


async def game_player(uid: int):
    """Игрок мини-игр. Новичку: стиль Combat и 2.5 млн баунти/хонора. Создателю — все предметы и мастери."""
    if uid not in _game_ready:
        st = await pool().execute("INSERT INTO game_players (user_id, bounty, honor) VALUES ($1,$2,$2) "
                                  "ON CONFLICT DO NOTHING", uid, GD.REP_START)
        await game_give(uid, "style", GD.BASE_STYLE)
        if uid == CREATOR_ID:
            await game_seed_creator()
        _game_ready.add(uid)
        if st.endswith(" 1"):
            LOG.info("мини-игры: новый игрок %s", uid)
    return await pool().fetchrow("SELECT * FROM game_players WHERE user_id=$1", uid)


async def game_seed_creator() -> None:
    """У создателя есть всё (включая Triple Dark Blade) и всё открыто."""
    uid = CREATOR_ID
    rows = ([(uid, "fruit", k, now_ts(), True) for k in GD.FRUIT_NAMES]
            + [(uid, "sword", k, now_ts(), False) for k, *_ in GD.SWORDS]
            + [(uid, "weapon", k, now_ts(), False) for k, *_ in GD.WEAPONS]
            + [(uid, "style", k, now_ts(), False) for k, *_ in GD.STYLES]
            + [(uid, "title", k, now_ts(), False) for k, *_ in GD.TITLES])
    await pool().executemany("INSERT INTO game_items (user_id, kind, key, got_at, perm) VALUES ($1,$2,$3,$4,$5) "
                             "ON CONFLICT (user_id, kind, key) DO UPDATE SET perm = game_items.perm OR EXCLUDED.perm", rows)
    await pool().executemany("INSERT INTO game_mast (user_id, kind, key, mastery) VALUES ($1,$2,$3,$4) "
                             "ON CONFLICT (user_id, kind, key) DO UPDATE SET mastery=EXCLUDED.mastery",
                             [(uid, k, key, GD.MASTERY_MAX) for _u, k, key, _t, _p in rows if k != "title"])


async def game_give(uid: int, kind: str, key: str, perm: bool = False) -> bool:
    """Выдаёт предмет (по 1 экземпляру). True — предмет новый (или фрукт стал Permanent)."""
    st = await pool().execute(
        "INSERT INTO game_items (user_id, kind, key, got_at, perm) VALUES ($1,$2,$3,$4,$5) "
        "ON CONFLICT (user_id, kind, key) DO UPDATE SET perm=TRUE WHERE $5 AND NOT game_items.perm",
        uid, kind, key, now_ts(), perm)
    if st.endswith(" 1") and uid != CREATOR_ID:
        first = await pool().fetchval("SELECT 1 FROM game_items WHERE kind=$1 AND key=$2 AND user_id<>$3 AND user_id<>$4 LIMIT 1",
                                      kind, key, uid, CREATOR_ID)
        if not first:
            asyncio.create_task(game_announce_first(uid, kind, key))
    return st.endswith(" 1")


async def game_has(uid: int, kind: str, key: str) -> bool:
    return bool(await pool().fetchval("SELECT 1 FROM game_items WHERE user_id=$1 AND kind=$2 AND key=$3", uid, kind, key))


async def game_inventory(uid: int) -> dict[str, dict[str, bool]]:
    """{вид: {ключ: perm}} — только известные предметы."""
    out: dict[str, dict[str, bool]] = {k: {} for k in GAME_KINDS}
    for r in await pool().fetch("SELECT kind, key, perm FROM game_items WHERE user_id=$1 ORDER BY got_at", uid):
        if r["kind"] in out and r["key"] in GAME_NAME_MAP.get(r["kind"], {}):
            out[r["kind"]][r["key"]] = bool(r["perm"])
    return out


async def game_mastery_map(uid: int) -> dict[tuple[str, str], int]:
    return {(r["kind"], r["key"]): int(r["mastery"]) for r in await pool().fetch(
        "SELECT kind, key, mastery FROM game_mast WHERE user_id=$1", uid)}


async def game_add_mastery(uid: int, kind: str, key: str, n: int) -> int:
    return int(await pool().fetchval(
        # ::int обязательно: без него Postgres считает LEAST($4,$5) текстом и запрос падает — мастери не сохранялось
        "INSERT INTO game_mast (user_id, kind, key, mastery) VALUES ($1,$2,$3,LEAST($4::int,$5::int)) "
        "ON CONFLICT (user_id, kind, key) DO UPDATE SET mastery=LEAST(game_mast.mastery + $4::int, $5::int) RETURNING mastery",
        uid, kind, key, n, GD.MASTERY_MAX))


async def game_count(uid: int, name: str, n: int = 1) -> None:
    await pool().execute("INSERT INTO game_counters (user_id, name, value) VALUES ($1,$2,$3) "
                         "ON CONFLICT (user_id, name) DO UPDATE SET value = game_counters.value + EXCLUDED.value",
                         uid, name, n)


async def game_set_max(uid: int, name: str, value: int) -> None:
    await pool().execute("INSERT INTO game_counters (user_id, name, value) VALUES ($1,$2,$3) "
                         "ON CONFLICT (user_id, name) DO UPDATE SET value = GREATEST(game_counters.value, EXCLUDED.value)",
                         uid, name, value)


async def game_counters(uid: int) -> dict:
    c = {r["name"]: int(r["value"]) for r in await pool().fetch(
        "SELECT name, value FROM game_counters WHERE user_id=$1", uid)}
    inv = await game_inventory(uid)
    c["fruits"], c["styles"], c["titles"] = len(inv["fruit"]), len(inv["style"]), len(inv["title"])
    c["mastery"] = int(await pool().fetchval("SELECT COALESCE(SUM(mastery),0) FROM game_mast WHERE user_id=$1", uid))
    p = await pool().fetchrow("SELECT bounty, honor FROM game_players WHERE user_id=$1", uid)
    c["rep"] = max(int(p["bounty"]), int(p["honor"])) if p else 0
    return c


# ---------------------------- открытия (первым узнал способ получения) ----------------------------
async def game_discover(what: str, uid: int) -> None:
    if uid == CREATOR_ID:  # у создателя всё и так есть — его получения ничего не открывают
        return
    await pool().execute("INSERT INTO game_discovered (what, user_id, at) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
                         what, uid, now_ts())


async def game_discovered() -> dict[str, int]:
    return {r["what"]: int(r["user_id"]) for r in await pool().fetch("SELECT what, user_id FROM game_discovered")}


def known_for(viewer: int, disc: dict, what: str) -> bool:
    return viewer == CREATOR_ID or what in disc


# ---------------------------- достижения ----------------------------
async def game_check(uid: int) -> list[str]:
    """Проверяет достижения, выдаёт награды. Возвращает строки для уведомления."""
    lines: list[str] = []
    done = {r["key"] for r in await pool().fetch("SELECT key FROM game_ach WHERE user_id=$1", uid)}
    for _ in range(4):  # награда (титул) может сразу открыть следующее достижение
        c = await game_counters(uid)
        fresh = False
        for a in GD.ACHIEVEMENTS:
            if a["key"] in done or c.get(a["counter"], 0) < a["goal"]:
                continue
            st = await pool().execute("INSERT INTO game_ach (user_id, key, done_at) VALUES ($1,$2,$3) "
                                      "ON CONFLICT DO NOTHING", uid, a["key"], now_ts())
            done.add(a["key"])
            if not st.endswith(" 1"):
                continue
            kind, key = a["reward"]
            await game_give(uid, kind, key)
            await game_discover("ach:" + a["key"], uid)
            lines.append(f"{e(72)} <b>{esc(a['name'])}</b>\n    Награда: {GAME_KIND_ONE[kind]} "
                         f"<b>{esc(game_item_name(kind, key))}</b>")
            fresh = True
        if not fresh:
            break
    return lines


async def game_notify(uid: int, lines: list[str], head: str = "Новое достижение!") -> None:
    if lines:
        await dm(uid, f"({{72}})<b>{head}</b>\n" + "\n".join(lines))


# ---------------------------- меню ----------------------------
GAMES_HEAD = "({72})<b>Мини игры</b>\n"


def games_menu_markup() -> InlineKeyboardMarkup:
    return kb([gbtn("Гача", "g_gacha", "gacha"), gbtn("PVP", "g_pvp", "pvp")], [btn("Назад", "menu_back")])


async def games_menu_text(uid: int) -> str:
    await game_player(uid)
    c = await game_counters(uid)
    return (f"{GAMES_HEAD}<blockquote>{gi('gacha')} <b>Гача</b> — виртуальная крутка фруктов.\n"
            f"{gi('pvp')} <b>PVP</b> — комбо, инвентарь, крафт, достижения и бои <code>!пвп</code>.</blockquote>\n"
            f"Фруктов: <b>{c['fruits']}/{GAME_TOTAL['fruit']}</b> • Стилей боя: <b>{c['styles']}/{GAME_TOTAL['style']}</b>")


@dp.callback_query(F.data == "g_menu")
async def g_menu(cb: CallbackQuery):
    await gshow(cb, await games_menu_text(cb.from_user.id), games_menu_markup())


def pvp_menu_markup() -> InlineKeyboardMarkup:
    return kb([gbtn("Мое комбо", "g_combo", "combo"), gbtn("Инвентарь", "g_inv", "inv")],
              [gbtn("Крафт", "g_craft", "craft"), gbtn("Достижения", "g_ach", "ach")],
              [gbtn("Информация", "g_info", "info")], [btn("Назад", "g_menu")])


def rep_line(p) -> str:
    side = p["side"] if p["side"] in SIDES else "pirate"
    sq, name, rep_name, col = SIDES[side]
    return f"{sq} <b>{name}</b> • {rep_name}: <b>{thousands(int(p[col]))}</b>"


@dp.callback_query(F.data == "g_pvp")
async def g_pvp(cb: CallbackQuery):
    uid = cb.from_user.id
    p = await game_player(uid)
    c = await game_counters(uid)
    text = (f"{gi('pvp')} <b>PVP</b>\n{rep_line(p)}\n"
            f"Боёв: <b>{c.get('pvp_games', 0)}</b> • Побед: <b>{c.get('pvp_wins', 0)}</b> • "
            f"Лучшая серия: <b>{c.get('pvp_best_streak', 0)}</b>\n"
            f"<blockquote>Бой: напишите <code>!пвп</code> в теме {link('Чат', LINKS['chat_topic'])} — "
            f"или ответом на сообщение игрока, чтобы вызвать его.</blockquote>")
    await gshow(cb, text, pvp_menu_markup())


# ---------------------------- комбо ----------------------------
COMBO_SLOTS = ["style", "fruit", "sword", "weapon"]


async def game_combo_get(uid: int, inv: dict | None = None) -> dict:
    """Комбо игрока. Стиль по умолчанию — Combat. Предметы, которых уже нет, не учитываются."""
    p = await game_player(uid)
    try:
        combo = json.loads(p["combo"] or "{}")
    except ValueError:
        combo = {}
    inv = inv or await game_inventory(uid)
    combo = {k: v for k, v in combo.items() if k in COMBO_SLOTS and v in inv.get(k, {})}
    combo.setdefault("style", GD.BASE_STYLE)
    return combo


async def combo_lines(uid: int) -> list[tuple[str, str, str]]:
    """[(slot, html-иконка+название, мастери)]"""
    inv = await game_inventory(uid)
    combo, icons, mast = await game_combo_get(uid, inv), await trade_icons(), await game_mastery_map(uid)
    out = []
    for slot in COMBO_SLOTS:
        key = combo.get(slot)
        if key:
            name = f"{game_em(icons, slot, key, inv[slot].get(key, False))} {esc(game_item_name(slot, key))}"
            m = f"{mast.get((slot, key), 0)}/{GD.MASTERY_MAX}"
        else:
            name, m = "—", ""
        out.append((slot, name, m))
    return out


@dp.callback_query(F.data == "g_combo")
async def g_combo(cb: CallbackQuery):
    uid = cb.from_user.id
    p = await game_player(uid)
    rows = []
    for slot, name, m in await combo_lines(uid):
        rows.append(f"{gi(SLOT_GI[slot])} <b>{SLOT_LABEL[slot]}:</b> {name}" + (f" • мастери {m}" if m else ""))
    stat = GD.STAT_CHOICES.get(p["stat"], "Фрукт")
    text = (f"{gi('combo')} <b>Мое комбо</b>\n{rep_line(p)}\n<blockquote>" + "\n".join(rows) + "</blockquote>\n"
            f"{gi('stats')} <b>Статистика:</b> максимум на «{stat}»\n<i>Комбо используется в PvP.</i>")
    await gshow(cb, text, kb([gbtn("Редактировать комбо", "g_cedit", "edit", "success")], [btn("Назад", "g_pvp")]))


def combo_edit_markup(side: str) -> InlineKeyboardMarkup:
    side = side if side in SIDES else "pirate"
    return kb([btn("🟥 Пират", "g_side_pirate", style="success" if side == "pirate" else None),
               btn("🟦 Моряк", "g_side_marine", style="success" if side == "marine" else None)],
              [gbtn("Стиль Боя", "g_cp_style_0", "style"), gbtn("Фрукт", "g_cp_fruit_0", "fruit")],
              [gbtn("Меч", "g_cp_sword_0", "sword"), gbtn("Оружие", "g_cp_weapon_0", "weapon")],
              [gbtn("Статистика", "g_stats", "stats")], [btn("Назад", "g_combo")])


@dp.callback_query(F.data == "g_cedit")
async def g_combo_edit(cb: CallbackQuery):
    uid = cb.from_user.id
    p = await game_player(uid)
    side = p["side"] if p["side"] in SIDES else "pirate"
    sq, side_name, rep_name, col = SIDES[side]
    other = SIDES["marine" if side == "pirate" else "pirate"]
    lines = await combo_lines(uid)
    stat = GD.STAT_CHOICES.get(p["stat"], "Фрукт")
    items_html = "".join(f"<li>{gi(SLOT_GI[s])} <b>{SLOT_LABEL[s]}:</b> {n}" + (f" — мастери {m}" if m else "") + "</li>"
                         for s, n, m in lines)
    rich = (f"<h2>{gi('edit')} Редактирование комбо</h2>"
            f"<p>Сейчас вы играете за сторону <b>{sq} {side_name}</b>.</p>"
            f"<p>{rep_name}: <b>{thousands(int(p[col]))}</b> • {other[2]}: <b>{thousands(int(p[other[3]]))}</b> "
            f"<i>(у каждой стороны свой счётчик, максимум {thousands(GD.REP_MAX)})</i></p>"
            f"<h3>Текущее комбо</h3><ul>{items_html}</ul>"
            f"<h3>{gi('stats')} Статистика</h3><p>Максимум вкачан в «<b>{stat}</b>».</p>"
            f"<blockquote>Выберите сторону или нажмите на слот, чтобы поменять предмет.</blockquote>")
    plain = (f"{gi('edit')} <b>Редактирование комбо</b>\n{SEP}\n"
             f"Сторона: <b>{sq} {side_name}</b>\n{rep_name}: <b>{thousands(int(p[col]))}</b> • "
             f"{other[2]}: <b>{thousands(int(p[other[3]]))}</b>\n<blockquote>"
             + "\n".join(f"{gi(SLOT_GI[s])} <b>{SLOT_LABEL[s]}:</b> {n}" + (f" — мастери {m}" if m else "")
                         for s, n, m in lines)
             + f"</blockquote>\n{gi('stats')} Статистика: максимум в «<b>{stat}</b>»\n{SEP}\n"
               "<i>Выберите сторону или слот, чтобы поменять предмет.</i>")
    await gshow_article(cb, rich, plain, combo_edit_markup(side))


@dp.callback_query(F.data.startswith("g_side_"))
async def g_side(cb: CallbackQuery):
    side = cb.data.removeprefix("g_side_")
    if side not in SIDES:
        await cb.answer()
        return
    await game_player(cb.from_user.id)
    await pool().execute("UPDATE game_players SET side=$2 WHERE user_id=$1", cb.from_user.id, side)
    await g_combo_edit(cb)


@dp.callback_query(F.data.startswith("g_cp_"))
async def g_combo_pick(cb: CallbackQuery):
    uid = cb.from_user.id
    _, _, slot, page = cb.data.split("_", 3)
    if slot not in COMBO_SLOTS or not page.isdigit():
        await cb.answer()
        return
    inv = await game_inventory(uid)
    order = list(GAME_NAME_MAP[slot])  # порядок как в списках game_data
    keys = [k for k in order if k in inv[slot]]
    combo = await game_combo_get(uid, inv)
    page, per = int(page), 12
    icons = await trade_icons()
    rows, row = [], []
    for k in keys[page * per:(page + 1) * per]:
        row.append(btn(game_item_name(slot, k), f"g_cs_{slot}_{k}", icon_id=game_icon_id(icons, slot, k, inv[slot][k]),
                       style="success" if combo.get(slot) == k else None))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    nav = []
    if page > 0:
        nav.append(btn("◀️", f"g_cp_{slot}_{page - 1}"))
    if (page + 1) * per < len(keys):
        nav.append(btn("▶️", f"g_cp_{slot}_{page + 1}"))
    if nav:
        rows.append(nav)
    if slot != "style" and combo.get(slot):
        rows.append([btn("Снять предмет", f"g_cs_{slot}_-")])
    total = GAME_TOTAL[slot]
    text = (f"{gi(SLOT_GI[slot])} <b>{SLOT_LABEL[slot]}</b> • у вас {len(keys)}/{total}\n"
            + ("Выберите предмет для комбо:" if keys else "У вас пока нет предметов этого типа."))
    await gshow(cb, text, kb(*rows, [btn("Назад", "g_cedit")]))


@dp.callback_query(F.data.startswith("g_cs_"))
async def g_combo_set(cb: CallbackQuery):
    uid = cb.from_user.id
    _, _, slot, key = cb.data.split("_", 3)
    if slot not in COMBO_SLOTS:
        await cb.answer()
        return
    inv = await game_inventory(uid)
    combo = await game_combo_get(uid, inv)
    if key == "-":
        combo.pop(slot, None)
    elif key not in inv[slot]:
        await cb.answer("Этого предмета нет в инвентаре.", show_alert=True)
        return
    else:
        combo[slot] = key
    await pool().execute("UPDATE game_players SET combo=$2 WHERE user_id=$1", uid, json.dumps(combo))
    await g_combo_edit(cb)


@dp.callback_query(F.data.in_({"g_stats", "g_stat_fruit", "g_stat_sword", "g_stat_weapon"}))
async def g_stats(cb: CallbackQuery):
    uid = cb.from_user.id
    await game_player(uid)
    if cb.data != "g_stats":
        await pool().execute("UPDATE game_players SET stat=$2 WHERE user_id=$1", uid, cb.data.removeprefix("g_stat_"))
    p = await pool().fetchrow("SELECT stat FROM game_players WHERE user_id=$1", uid)
    chosen = p["stat"] if p["stat"] in GD.STAT_CHOICES else "fruit"
    lvl = GD.STAT_LEVEL

    def v(key: str) -> str:
        return f"<b>{lvl}</b>" if key == chosen else "0"

    text = (f"{gi('stats')} <b>Статистика</b>\n<blockquote>Уровень: <b>{lvl}</b> (максимальный)\n"
            f"❤️ Здоровье: <b>{thousands(GD.PVP_HP)}</b> • ⚡ Энергия: <b>{thousands(GD.PVP_ENERGY)}</b></blockquote>\n"
            f"<blockquote>🥊 Melee: <b>{lvl}</b>\n🛡 Defense: <b>{lvl}</b>\n"
            f"{gi('sword')} Sword: {v('sword')}\n{gi('weapon')} Gun: {v('weapon')}\n{gi('fruit')} Blox Fruit: {v('fruit')}</blockquote>\n"
            "<i>Как в Blox Fruits на максимальном уровне: Melee и Defense вкачаны всегда, а третий максимум — "
            "только в одно из трёх. Выбранный тип бьёт в PvP заметно сильнее, остальные — слабее.</i>")
    await gshow(cb, text, kb([btn(n, f"g_stat_{k}", icon_id=GI[k], style="success" if k == chosen else None)
                              for k, n in GD.STAT_CHOICES.items()], [btn("Назад", "g_cedit")]))


# ---------------------------- инвентарь ----------------------------
@dp.callback_query(F.data == "g_inv")
async def g_inv(cb: CallbackQuery):
    uid = cb.from_user.id
    await game_player(uid)
    inv = await game_inventory(uid)
    c = await game_counters(uid)
    rows = [[btn(f"{GAME_KINDS[k]}  {len(inv[k])}/{GAME_TOTAL[k]}", f"g_inv_{k}",
                 icon_id=GI[SLOT_GI[k]] if k in SLOT_GI else None)] for k in GAME_KINDS]
    extra = f"\n❤️ Сердце Левиафана: <b>{c.get('hearts', 0)}</b>" if c.get("hearts") else ""
    await gshow(cb, f"{gi('inv')} <b>Инвентарь</b>\nКаждого предмета — по 1 экземпляру.{extra}\nВыберите раздел:",
                kb(*rows, [btn("💎 Купить фрукты за Gram", "g_shop")], [btn("Назад", "g_pvp")]))


@dp.callback_query(F.data.startswith("g_inv_"))
async def g_inv_kind(cb: CallbackQuery):
    uid, kind = cb.from_user.id, cb.data.removeprefix("g_inv_")
    if kind not in GAME_KINDS:
        await cb.answer()
        return
    inv = await game_inventory(uid)
    icons, mast = await trade_icons(), await game_mastery_map(uid)
    lines = []
    for k in GAME_NAME_MAP[kind]:
        if k not in inv[kind]:
            continue
        perm = inv[kind][k]
        name = esc(game_item_name(kind, k))
        if kind == "fruit":
            name += f" · {esc(GD.FRUIT_RU[k])}" + (" <b>(Permanent)</b>" if perm else "")
        line = f"{game_em(icons, kind, k, perm)} {name}"
        if kind != "title":
            line += f" — мастери {mast.get((kind, k), 0)}/{GD.MASTERY_MAX}"
        lines.append(line)
    body = "\n".join(lines) or "— пока пусто"
    extra = [[btn("💎 Купить за Gram", "g_shop")]] if kind == "fruit" else []
    await gshow(cb, f"{gi('inv')} <b>{GAME_KINDS[kind]}</b> • {len(inv[kind])}/{GAME_TOTAL[kind]}\n"
                    f"<blockquote expandable>{body}</blockquote>", kb(*extra, [btn("Назад", "g_inv")]))


# ---------------------------- крафт ----------------------------
EVENT_NAMES = {**{k: n for k, (n, _e) in SEA_EVENTS.items()}, **{k: n for k, (n, _e) in EVENTS.items()},
               "raid": "Рейд (любой)", "trial": "Триал (любой)"}
CRAFT_GROUPS = {"style": "Стили боя", "sword": "Мечи", "weapon": "Оружия"}


async def game_craft_missing(uid: int, ck: tuple, inv: dict, mast: dict, c: dict) -> list[str]:
    spec, missing = GD.CRAFTS[ck], []
    for kind, keys in spec.get("items", []):
        opts = keys.split("|")
        if not any(o in inv.get(kind, {}) for o in opts):
            missing.append(" / ".join(game_item_name(kind, o) for o in opts))
    for kind, key, need in spec.get("mastery", []):
        if key not in inv.get(kind, {}):
            missing.append(f"нет: {game_item_name(kind, key)}")
        elif mast.get((kind, key), 0) < need:
            missing.append(f"{game_item_name(kind, key)}: мастери {mast.get((kind, key), 0)}/{need}")
    t = spec.get("title")
    if t and t not in inv.get("title", {}):
        missing.append(f"титул «{game_item_name('title', t)}»")
    if spec.get("heart") and c.get("hearts", 0) < spec["heart"]:
        missing.append(f"Сердце Левиафана: {c.get('hearts', 0)}/{spec['heart']}")
    left = [EVENT_NAMES.get(x, x) for x in spec.get("helped", []) if c.get("h_" + x, 0) < 1]
    if left:
        missing.append("помочь с заявками: " + ", ".join(left))
    return missing


@dp.callback_query(F.data == "g_craft")
async def g_craft(cb: CallbackQuery):
    await game_player(cb.from_user.id)
    rows = [[btn(title, f"g_crg_{k}", icon_id=GI[k])] for k, title in CRAFT_GROUPS.items()]
    await gshow(cb, f"{gi('craft')} <b>Крафт</b>\n<blockquote>Способ создания предмета скрыт, пока кто-нибудь "
                    "из участников не скрафтит его первым. Когда условия выполнены — кнопка появится сама.</blockquote>",
                kb(*rows, [btn("Назад", "g_pvp")]))


@dp.callback_query(F.data.startswith("g_crg_"))
async def g_craft_group_cb(cb: CallbackQuery):
    await g_craft_group(cb, cb.data.removeprefix("g_crg_"))


async def g_craft_group(cb: CallbackQuery, group: str):
    uid = cb.from_user.id
    if group not in CRAFT_GROUPS:
        await cb.answer()
        return
    inv, mast, c, disc = await game_inventory(uid), await game_mastery_map(uid), await game_counters(uid), await game_discovered()
    lines, rows = [], []
    for ck in (k for k in GD.CRAFTS if k[0] == group):
        kind, key = ck
        name = esc(game_item_name(kind, key))
        if key in inv[kind]:
            lines.append(f"✅ <b>{name}</b>")
            continue
        miss = await game_craft_missing(uid, ck, inv, mast, c)
        if not miss:
            lines.append(f"🛠 <b>{name}</b> — можно создать!")
            rows.append([btn(f"Создать: {game_item_name(kind, key)}", f"g_mk_{kind}_{key}", icon_id=GI["craft"],
                             style="success")])
        elif known_for(uid, disc, f"craft:{kind}:{key}"):
            lines.append(f"🔒 <b>{name}</b>\n      нужно: {esc('; '.join(miss))}")
        else:
            lines.append(f"🔒 <b>{name}</b> — ❓ способ создания пока никто не открыл")
    await gshow(cb, f"{gi('craft')} <b>Крафт: {CRAFT_GROUPS[group]}</b>\n<blockquote expandable>"
                    + "\n".join(lines) + "</blockquote>", kb(*rows, [btn("Назад", "g_craft")]))


@dp.callback_query(F.data.startswith("g_mk_"))
async def g_craft_make(cb: CallbackQuery):
    uid = cb.from_user.id
    kind, _, key = cb.data.removeprefix("g_mk_").partition("_")
    ck = (kind, key)
    if ck not in GD.CRAFTS:
        await cb.answer()
        return
    spec = GD.CRAFTS[ck]
    async with lock_for("craft", uid):
        inv, mast, c = await game_inventory(uid), await game_mastery_map(uid), await game_counters(uid)
        if key in inv[kind]:
            await cb.answer("Этот предмет уже есть.", show_alert=True)
            return
        miss = await game_craft_missing(uid, ck, inv, mast, c)
        if miss:
            await cb.answer("Не хватает: " + "; ".join(miss)[:180], show_alert=True)
            return
        if spec.get("heart"):
            await game_count(uid, "hearts", -int(spec["heart"]))
        await game_give(uid, kind, key)
        await game_discover(f"craft:{kind}:{key}", uid)
        lines = await game_check(uid)
    await cb.answer(f"Создано: {game_item_name(kind, key)}!", show_alert=True)
    await g_craft_group(cb, kind)
    await game_notify(uid, lines)


# ---------------------------- достижения ----------------------------
ACH_GROUPS = {"sw": ("Мечи", "sw_", "sword"), "wp": ("Оружия", "wp_", "weapon"), "tt": ("Титулы", "tt_", "ach")}


@dp.callback_query(F.data == "g_ach")
async def g_ach(cb: CallbackQuery):
    uid = cb.from_user.id
    await game_player(uid)
    done = {r["key"] for r in await pool().fetch("SELECT key FROM game_ach WHERE user_id=$1", uid)}
    rows = [[btn(f"{label}  {sum(1 for a in GD.ACHIEVEMENTS if a['key'].startswith(pre) and a['key'] in done)}/"
                 f"{sum(1 for a in GD.ACHIEVEMENTS if a['key'].startswith(pre))}", f"g_ach_{g}", icon_id=GI[icon])]
            for g, (label, pre, icon) in ACH_GROUPS.items()]
    await gshow(cb, f"{gi('ach')} <b>Достижения</b>\n<blockquote>Условие достижения скрыто, пока его кто-нибудь "
                    "не выполнит первым. Титулы можно надеть в профиле.</blockquote>", kb(*rows, [btn("Назад", "g_pvp")]))


@dp.callback_query(F.data.startswith("g_ach_"))
async def g_ach_group(cb: CallbackQuery):
    uid, g = cb.from_user.id, cb.data.removeprefix("g_ach_")
    if g not in ACH_GROUPS:
        await cb.answer()
        return
    label, pre, _icon = ACH_GROUPS[g]
    done = {r["key"] for r in await pool().fetch("SELECT key FROM game_ach WHERE user_id=$1", uid)}
    c, disc = await game_counters(uid), await game_discovered()
    lines = []
    for a in (x for x in GD.ACHIEVEMENTS if x["key"].startswith(pre)):
        reward = esc(game_item_name(*a["reward"]))
        if a["key"] in done:
            lines.append(f"✅ {reward}")
        elif known_for(uid, disc, "ach:" + a["key"]):
            lines.append(f"▫️ {reward}\n      {thousands(min(c.get(a['counter'], 0), a['goal']))}/{thousands(a['goal'])} "
                         f"{GD.COUNTER_RU.get(a['counter'], a['counter'])}")
        else:
            lines.append(f"❓ {reward} — условие пока никто не открыл")
    await gshow(cb, f"{gi('ach')} <b>{label}</b>\n<blockquote expandable>{chr(10).join(lines)}</blockquote>",
                kb([btn("Назад", "g_ach")]))


# ---------------------------- информация ----------------------------
@dp.callback_query(F.data == "g_info")
async def g_info(cb: CallbackQuery):
    """Информация: правила PvP, мастери, награды и как получить предметы (раскрывающиеся блоки).
    Способ получения предмета виден, только когда кто-то из участников уже получил его первым."""
    uid = cb.from_user.id
    owned = {(r["kind"], r["key"]) for r in await pool().fetch(
        "SELECT DISTINCT kind, key FROM game_items WHERE user_id<>$1", CREATOR_ID)}
    heart_open = uid == CREATOR_ID or bool(await pool().fetchval(
        "SELECT 1 FROM game_counters WHERE name='hearts_got' AND value>0 AND user_id<>$1 LIMIT 1", CREATOR_ID))
    icons = await trade_icons()

    def revealed(kind: str, key: str) -> bool:
        return uid == CREATOR_ID or (kind, key) in owned or (kind, key) == ("style", GD.BASE_STYLE)

    short: dict[str, list[str]] = {}  # для запасного обычного сообщения: только открытые предметы

    def item_rows(kind: str, keys: list[str]) -> tuple[list[str], int]:
        rows, n = [], 0
        short[kind] = []
        for key in keys:
            name = f"{game_em(icons, kind, key)} <b>{esc(game_item_name(kind, key))}</b>"
            if revealed(kind, key):
                n += 1
                src = "; ".join(esc(x) for x in item_sources(kind, key)) or "—"
                if (kind, key) == ("style", GD.BASE_STYLE):
                    src = "есть у всех с самого начала"
                rows.append(f"{name} — {src}")
                short[kind].append(f"{name} — {src}")
            else:
                rows.append(f"{name} — ❓ откроется, когда кто-то из участников получит его первым")
        hidden = len(keys) - n
        if hidden:
            short[kind].append(f"❓ Ещё не открыто: {hidden}")
        return rows, n

    w_lo, w_hi = PVP_WIN_MASTERY
    l_lo, l_hi = PVP_LOSE_MASTERY
    sections = [
        ("⚔️ Как начать бой", [
            f"Напишите <code>!пвп</code> в теме {link('Чат', LINKS['chat_topic'])} — откроется комната на 2 человек. "
            "Если за 10 минут никто не нажмёт «Принять бой», комната закроется.",
            "<code>!пвп</code> ответом на сообщение — вызов конкретного игрока. Отказаться нельзя: он нажимает «Готов».",
            "Команду можно писать раз в 10 минут."]),
        ("🎯 Ход боя", [
            f"У обоих максимальный уровень, ❤️ {thousands(GD.PVP_HP)} здоровья и ⚡ {thousands(GD.PVP_ENERGY)} энергии.",
            "Кто ходит первым — решает бот, поэтому первый удар боя — вполсилы.",
            "Удары — предметами из вашего комбо: стиль боя, фрукт, меч, оружие. Каждый тратит энергию, "
            "«Отдышаться» возвращает её. На ход 2 минуты — иначе поражение.",
            "Сила удара зависит от предмета, его мастери и вашей статистики."]),
        ("📈 Мастери — как получать", [
            f"Только в PvP. После боя каждый предмет в комбо получает мастери: победитель — <b>{w_lo}–{w_hi}</b>, "
            f"проигравший — <b>{l_lo}–{l_hi}</b>.",
            "Мастери начисляется после каждого боя, даже если с этим соперником кулдаун наград 3/3.",
            f"Максимум — <b>{GD.MASTERY_MAX}</b> на предмет. Хотите прокачать предмет — поставьте его в комбо.",
            "Мастери усиливает удары и нужно для крафтов (например, стили V2 — когда V1 прокачан на 400)."]),
        ("🏴‍☠️ Bounty и Honor", [
            f"Новичок начинает с {thousands(GD.REP_START)} Bounty и {thousands(GD.REP_START)} Honor.",
            "🟥 Пират копит Bounty, 🟦 Моряк — Honor. Сторона выбирается в «Редактировать комбо», "
            f"у каждой стороны свой счётчик (максимум {thousands(GD.REP_MAX)}).",
            "Победитель получает награду своей стороны, проигравший теряет половину этой суммы."]),
        ("⏳ Кулдаун наград", [
            "С одним и тем же соперником Bounty/Honor даются за 3 боя: каждый бой — очко кулдауна (до 3/3).",
            "Одно очко спадает через 24 часа, все три — через 72 часа. С каждым соперником — свой счётчик.",
            "На 3/3 воевать можно — мастери начисляется, а Bounty/Honor нет."]),
        ("📊 Статистика", [
            "Как в Blox Fruits на максимальном уровне: Melee и Defense вкачаны всегда, третий максимум — "
            "в одно из трёх: фрукт, меч или оружие. Выбранный тип бьёт заметно сильнее."]),
    ]
    styles, n_st = item_rows("style", list(GAME_NAME_MAP["style"]))
    swords, n_sw = item_rows("sword", [k for k in GAME_NAME_MAP["sword"] if k != GD.CREATOR_SWORD])
    weapons, n_wp = item_rows("weapon", list(GAME_NAME_MAP["weapon"]))
    heart = [f"❤️ <b>Сердце Левиафана</b> — " + (
        f"заявка «Левиафан», в заявке от {GROUP_MIN} человек (с создателем), шанс {int(GROUP_CHANCE * 100)}%: "
        "если выпало — получает вся группа. Нужно для крафта Sanguine Art." if heart_open else
        "❓ откроется, когда кто-то из участников получит его первым")]
    fruits = ["🎰 Гача — раз в 2 часа, шансы — в разделе «Гача» → «Шансы».",
              "💎 Магазин — Permanent-фрукты за Gram (Инвентарь → «Купить фрукты за Gram»)."]
    items = [(f"🥋 Стили боя • открыто {n_st}/{len(styles)}", styles),
             (f"🗡 Мечи • открыто {n_sw}/{len(swords)}", swords),
             (f"🔫 Оружия • открыто {n_wp}/{len(weapons)}", weapons),
             ("❤️ Особые предметы", heart), ("🍎 Фрукты", fruits)]
    intro = "Способ получения предмета откроется для всех, когда кто-то из участников чата получит его первым."

    def details(title: str, lines: list[str]) -> str:
        return f"<details><summary><b>{title}</b></summary>" + "".join(f"<p>{x}</p>" for x in lines) + "</details>"

    rich = (f"<h2>{gi('info')} Информация</h2>" + "".join(details(t, l) for t, l in sections)
            + f"<h3>Как получить предметы</h3><p><i>{intro}</i></p>" + "".join(details(t, l) for t, l in items))
    plain = (f"{gi('info')} <b>Информация</b>\n{PROFILE_SEP}\n"
             + "\n".join(f"<b>{t}</b>\n<blockquote expandable>" + "\n".join("• " + x for x in l) + "</blockquote>"
                         for t, l in sections)
             + f"\n{PROFILE_SEP}\n<b>Как получить предметы</b>\n<i>{intro}</i>\n"
             + "\n".join(f"<b>{t}</b>\n<blockquote expandable>" + "\n".join(l) + "</blockquote>"
                         for t, l in zip([t for t, _l in items], [short["style"], short["sword"], short["weapon"], heart, fruits])))
    if len(plain) > 4000:  # лимит обычного сообщения — оставляем только названия открытых предметов
        for k in short:
            short[k] = [", ".join(x.split(" — ")[0] for x in short[k] if not x.startswith("❓"))] + \
                       [x for x in short[k] if x.startswith("❓")]
        plain = (f"{gi('info')} <b>Информация</b>\n<i>{intro}</i>\n"
                 + "\n".join(f"<b>{t}</b>\n<blockquote expandable>" + "\n".join(l) + "</blockquote>"
                             for t, l in zip([t for t, _l in items], [short["style"], short["sword"], short["weapon"], heart, fruits])))
    await gshow_article(cb, rich, plain, kb([btn("Назад", "g_pvp")]))


# ---------------------------- гача ----------------------------
def gacha_roll(rnd) -> str:
    keys = list(GD.GACHA_CHANCE)
    return rnd.choices(keys, weights=[GD.GACHA_CHANCE[k] for k in keys])[0]


@dp.callback_query(F.data == "g_gacha")
async def g_gacha(cb: CallbackQuery):
    uid = cb.from_user.id
    p = await game_player(uid)
    left = int(p["last_pull"]) + GD.GACHA_COOLDOWN - now_ts()
    inv = await game_inventory(uid)
    status = "✅ Крутка готова!" if left <= 0 else f"⏳ Следующая крутка через <b>{g_left(left)}</b>"
    text = (f"{gi('gacha')} <b>Гача</b>\n<blockquote>Виртуальная крутка раз в 2 часа. Выпадает случайный фрукт по шансам "
            "из игры. В инвентаре — по 1 фрукту каждого вида: повтор не сохраняется.</blockquote>\n"
            f"{status}\nФруктов: <b>{len(inv['fruit'])}/{GAME_TOTAL['fruit']}</b>")
    await gshow(cb, text, kb([gbtn("Крутить" if left <= 0 else "Ждём", "g_pull", "gacha", "success" if left <= 0 else None)],
                             [btn("📜 Шансы", "g_chances"), btn("💎 Магазин", "g_shop")], [btn("Назад", "g_menu")]))


@dp.callback_query(F.data == "g_chances")
async def g_chances(cb: CallbackQuery):
    icons = await trade_icons()
    lines = [f"{game_em(icons, 'fruit', k)} {esc(GD.FRUIT_NAMES[k])} — {v:g}%" for k, v in GD.GACHA_CHANCE.items()]
    await gshow(cb, f"{gi('gacha')} <b>Шансы гачи</b>\n<blockquote expandable>" + "\n".join(lines) + "</blockquote>",
                kb([btn("Назад", "g_gacha")]))


@dp.callback_query(F.data == "g_pull")
async def g_pull(cb: CallbackQuery):
    uid = cb.from_user.id
    async with lock_for("gacha", uid):
        p = await game_player(uid)
        left = int(p["last_pull"]) + GD.GACHA_COOLDOWN - now_ts()
        if left > 0:
            await cb.answer(f"Следующая крутка через {g_left(left)}", show_alert=True)
            return
        key = gacha_roll(random)
        today = now_ts() // 86400
        last_day = int(p["last_pull"]) // 86400 if p["last_pull"] else -1
        await pool().execute("UPDATE game_players SET last_pull=$2 WHERE user_id=$1", uid, now_ts())
        new = await game_give(uid, "fruit", key)
        await game_count(uid, "pulls")
        if today != last_day:
            await game_count(uid, "days")
        lines = await game_check(uid)
    icons = await trade_icons()
    rar = GD.RARITY_RU[GD.FRUIT_RARITY_OF[key]]
    got = (f"{game_em(icons, 'fruit', key)} <b>{esc(GD.FRUIT_NAMES[key])}</b> · {esc(GD.FRUIT_RU[key])} — {rar} "
           f"({GD.GACHA_CHANCE[key]:g}%)")
    note = "Фрукт добавлен в инвентарь!" if new else "Этот фрукт у вас уже есть — повтор не сохраняется."
    await gshow(cb, f"{gi('gacha')} <b>Гача</b>\nВам выпал фрукт:\n{got}\n<blockquote>{note}</blockquote>\n"
                    f"Следующая крутка через <b>{g_left(GD.GACHA_COOLDOWN)}</b>.",
                kb([gbtn("Инвентарь", "g_inv_fruit", "inv")], [btn("Назад", "g_gacha")]))
    await game_notify(uid, lines)


# ---------------------------- магазин за Gram ----------------------------
TON_WALLET = os.getenv("TON_WALLET", GD.TON_WALLET).strip()
TONCENTER_KEY = os.getenv("TONCENTER_API_KEY", "").strip()
_shop_check_last: dict[int, int] = {}


def shop_name(item: str) -> str:
    return GD.SHOP_SETS[item][0] if item in GD.SHOP_SETS else GD.FRUIT_NAMES.get(item, item)


def shop_fruits(item: str) -> list[str]:
    if item in GD.SHOP_SETS:
        rar = GD.SHOP_SETS[item][1]
        return [k for k, *_ in GD.FRUITS if GD.FRUIT_RARITY_OF[k] == rar]
    return [item]


@dp.callback_query(F.data == "g_shop")
async def g_shop(cb: CallbackQuery):
    icons = await trade_icons()
    rows, row = [], []
    for item, price in GD.SHOP.items():
        icon = None if item in GD.SHOP_SETS else game_icon_id(icons, "fruit", item, True)
        row.append(btn(f"{shop_name(item)} — {price:g}", f"g_buy_{item}", icon_id=icon))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    await gshow(cb, "💎 <b>Магазин Permanent-фруктов</b>\n<blockquote>Оплата в <b>Gram</b>. Купленный фрукт навсегда "
                    "появляется в инвентаре как Permanent и его можно поставить в комбо.\n"
                    "<b>Товар возврату не подлежит.</b></blockquote>\nЦены указаны в Gram:",
                kb(*rows, [btn("Назад", "g_inv")]))


async def shop_order(uid: int, item: str):
    row = await pool().fetchrow("SELECT * FROM game_orders WHERE user_id=$1 AND item=$2 AND status='pending' "
                                "AND created_at > $3 ORDER BY id DESC LIMIT 1", uid, item, now_ts() - 86400)
    if row:
        return row
    nano = int(round(GD.SHOP[item] * 1_000_000_000))
    code = f"DS{uid % 100000}-{secrets.token_hex(3).upper()}"
    return await pool().fetchrow("INSERT INTO game_orders (user_id, item, amount_nano, code, created_at) "
                                 "VALUES ($1,$2,$3,$4,$5) RETURNING *", uid, item, nano, code, now_ts())


@dp.callback_query(F.data.startswith("g_buy_"))
async def g_buy(cb: CallbackQuery):
    from urllib.parse import quote
    uid, item = cb.from_user.id, cb.data.removeprefix("g_buy_")
    if item not in GD.SHOP:
        await cb.answer()
        return
    if cb.message.chat.type != "private":
        await cb.answer("Покупка — только в личке с ботом.", show_alert=True)
        return
    inv = await game_inventory(uid)
    fruits = shop_fruits(item)
    if all(inv["fruit"].get(f) for f in fruits):
        await cb.answer("У вас уже есть этот Permanent-фрукт.", show_alert=True)
        return
    order = await shop_order(uid, item)
    price = GD.SHOP[item]
    icons = await trade_icons()
    what = ", ".join(f"{game_em(icons, 'fruit', f, True)} {esc(GD.FRUIT_NAMES[f])}" for f in fruits)
    url = (f"https://app.tonkeeper.com/transfer/{TON_WALLET}?amount={order['amount_nano']}"
           f"&text={quote(order['code'])}")
    text = (f"💎 <b>{esc(shop_name(item))}</b> — <b>{price:g} Gram</b>\n<blockquote>Вы получите (Permanent): {what}</blockquote>\n"
            f"<b>Как оплатить</b>\n1. Переведите <b>{price:g} Gram</b> на кошелёк:\n<code>{TON_WALLET}</code>\n"
            f"2. В комментарии к переводу обязательно укажите:\n<code>{order['code']}</code>\n"
            "3. Нажмите «Я оплатил» — бот проверит перевод и выдаст фрукт.\n"
            "<blockquote><b>Товар возврату не подлежит.</b> Без комментария бот не найдёт ваш платёж.</blockquote>")
    await gshow(cb, text, kb([btn("💎 Оплатить в Tonkeeper", url=url)],
                             [btn("Я оплатил", f"g_paid_{order['id']}", icon_id=GI["ready"], style="success")],
                             [btn("Назад", "g_shop")]))


async def ton_incoming(limit: int = 50) -> list[dict]:
    """Последние входящие переводы на кошелёк (toncenter.com, ключ TONCENTER_API_KEY — необязательно)."""
    params = {"address": TON_WALLET, "limit": str(limit), "archival": "true"}
    headers = {"X-API-Key": TONCENTER_KEY} if TONCENTER_KEY else {}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        async with session.get("https://toncenter.com/api/v2/getTransactions", params=params, headers=headers) as resp:
            data = await resp.json(content_type=None)
    if not data.get("ok"):
        raise RuntimeError(str(data.get("error") or data)[:200])
    out = []
    for tx in data.get("result", []):
        im = tx.get("in_msg") or {}
        if not im.get("source"):
            continue
        text = im.get("message") or ""
        if not text and isinstance(im.get("msg_data"), dict):
            text = im["msg_data"].get("text") or ""
            if text and not text.isprintable():
                try:
                    import base64
                    text = base64.b64decode(text).decode("utf-8", "ignore")
                except Exception:
                    pass
        out.append({"hash": (tx.get("transaction_id") or {}).get("hash", ""), "value": int(im.get("value") or 0),
                    "text": text.strip()})
    return out


async def shop_deliver(order) -> str:
    async with lock_for("order", order["id"]):
        st = await pool().execute("UPDATE game_orders SET status='paid', paid_at=$2 WHERE id=$1 AND status='pending'",
                                  order["id"], now_ts())
        if st.endswith(" 0"):
            return "already"
        uid = order["user_id"]
        await game_player(uid)
        for f in shop_fruits(order["item"]):
            await game_give(uid, "fruit", f, perm=True)
        lines = await game_check(uid)
    await game_notify(uid, lines)
    return "ok"


@dp.callback_query(F.data.startswith("g_paid_"))
async def g_paid(cb: CallbackQuery):
    uid = cb.from_user.id
    oid = cb.data.removeprefix("g_paid_")
    order = await pool().fetchrow("SELECT * FROM game_orders WHERE id=$1", int(oid)) if oid.isdigit() else None
    if not order or order["user_id"] != uid:
        await cb.answer("Заказ не найден.", show_alert=True)
        return
    if order["status"] == "paid":
        await cb.answer("Этот заказ уже оплачен и выдан.", show_alert=True)
        return
    if now_ts() - _shop_check_last.get(uid, 0) < 15:
        await cb.answer("Подождите 15 секунд перед следующей проверкой.", show_alert=True)
        return
    _shop_check_last[uid] = now_ts()
    try:
        txs = await ton_incoming()
    except Exception as exc:
        LOG.warning("toncenter: %s", exc)
        await cb.answer("Не удалось проверить блокчейн. Попробуйте через минуту.", show_alert=True)
        return
    for tx in txs:
        if tx["text"].upper() != order["code"].upper() or tx["value"] < order["amount_nano"] or not tx["hash"]:
            continue
        st = await pool().execute("INSERT INTO game_tx_used (hash, order_id, at) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
                                  tx["hash"], order["id"], now_ts())
        if st.endswith(" 0"):
            continue
        await pool().execute("UPDATE game_orders SET tx_hash=$2 WHERE id=$1", order["id"], tx["hash"])
        await shop_deliver(order)
        await gshow(cb, f"{e(20)} <b>Оплата получена!</b>\n{esc(shop_name(order['item']))} (Permanent) добавлен в инвентарь.",
                    kb([gbtn("Инвентарь", "g_inv_fruit", "inv")], [btn("Назад", "g_shop")]))
        return
    await cb.answer("Перевод пока не найден. Проверьте сумму и комментарий; блокчейну иногда нужна минута.",
                    show_alert=True)


@dp.message(Command("gramok"))
async def gramok_cmd(msg: Message):
    """/gramok КОД — создатель вручную подтверждает оплату заказа (если автопроверка не нашла перевод)."""
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        return
    a = command_args(msg)
    order = await pool().fetchrow("SELECT * FROM game_orders WHERE UPPER(code)=UPPER($1)", a[0]) if a else None
    if not order:
        await reply(msg, "Формат: <code>/gramok КОД</code> (код из комментария к переводу).")
        return
    res = await shop_deliver(order)
    await reply(msg, "Уже было выдано." if res == "already" else f"{e(20)} Выдано: {esc(shop_name(order['item']))}.")
    if res == "ok":
        await dm(order["user_id"], f"{e(20)} Оплата подтверждена: <b>{esc(shop_name(order['item']))}</b> (Permanent) "
                                   "добавлен в инвентарь.")


# ---------------------------- награды за заявки ----------------------------
def app_event_key(app) -> str | None:
    p = json_payload(app["payload"])
    if app["kind"] in ("sea", "event"):
        return p.get("event")
    if app["kind"] in ("raid", "trial"):
        return app["kind"]
    return None


GROUP_MIN = 5          # минимум человек в заявке (включая создателя)
GROUP_CHANCE = 0.75    # шанс на группу
GROUP_EV = {"leviathan": [("leviathan", "leviathan_heart")], "terror": [("terror", "shark_anchor")]}
GROUP_DROPS = {("leviathan", "leviathan_heart"), ("terror", "shark_anchor")}
GROUP_LABEL = {"leviathan_heart": "❤️ <b>Сердце Левиафана</b>", "shark_anchor": "⚓ <b>Shark Anchor</b>"}


async def game_on_app_closed(app_id: int) -> None:
    """Заявка завершена: помощникам — счётчики и шанс дропа. Срабатывает один раз на заявку."""
    try:
        st = await pool().execute("INSERT INTO game_app_done (app_id, at) VALUES ($1,$2) ON CONFLICT DO NOTHING",
                                  app_id, now_ts())
        if not st.endswith(" 1"):
            return
        app = await pool().fetchrow("SELECT * FROM applications WHERE id=$1", app_id)
        if not app or now_ts() - int(app["created_at"]) < GD.APP_MIN_AGE:
            return
        ev = app_event_key(app)
        if not ev or ev == "other":
            return
        helpers = [int(h) for h in dict.fromkeys(json_payload(app["payload"]).get("helpers", [])) if int(h) != app["user_id"]]
        if not helpers:
            return
        got: dict[int, list[str]] = {}
        icons = await trade_icons()
        for h in helpers:
            await game_player(h)
            await game_count(h, "helps")
            await game_count(h, "h_" + ev)
            if app["kind"] == "sea":
                await game_count(h, "sea_helps")
            elif app["kind"] == "event":
                await game_count(h, "event_helps")
            for kind, key, lo, hi in [d for d in GD.DROPS.get(ev, []) if (ev, d[1]) not in GROUP_DROPS]:
                if random.random() * 100 < random.uniform(lo, hi) and await game_give(h, kind, key):
                    await game_discover(f"drop:{ev}:{kind}:{key}", h)
                    got.setdefault(h, []).append(f"{game_em(icons, kind, key)} {GAME_KIND_ONE[kind]} "
                                                 f"<b>{esc(game_item_name(kind, key))}</b>")
        group = []
        members = list(dict.fromkeys([int(app["user_id"]), *helpers]))
        if len(members) >= GROUP_MIN and ev in GROUP_EV:
            for g_ev, g_key in GROUP_EV[ev]:
                if random.random() < GROUP_CHANCE:  # один бросок на группу
                    group = members
                    first_heart = g_key == "leviathan_heart" and not await pool().fetchval(
                        "SELECT 1 FROM game_counters WHERE name='hearts_got' AND value>0 AND user_id<>$1 LIMIT 1", CREATOR_ID)
                    if first_heart:  # сердце не идёт через game_give — объявляем первое получение отдельно
                        first_uid = next((u for u in group if u != CREATOR_ID), None)
                        if first_uid:
                            spawn(game_announce_first(first_uid, "item", "leviathan_heart"))
                    for u in group:
                        await game_player(u)
                        if g_key == "leviathan_heart":
                            await game_count(u, "hearts")
                            await game_count(u, "hearts_got")
                        else:
                            await game_give(u, "sword", g_key)
                        await game_discover(f"drop:{ev}:{g_key}", u)
                        got.setdefault(u, []).append(f"{GROUP_LABEL[g_key]} — выпало всей группе!")
        title = esc(app_title(app, json_payload(app["payload"])))
        for u in dict.fromkeys([*helpers, *group]):
            lines = await game_check(u)
            if got.get(u):
                await dm(u, f"{e(72)} <b>Награда за заявку {num(app_id)}</b> ({title})\n" + "\n".join(got[u]))
            await game_notify(u, lines)
    except Exception:
        LOG.exception("game_on_app_closed %s", app_id)


# ---------------------------- PvP ----------------------------
LINKS["chat_topic"] = "https://t.me/hubblox/7"
PVP_ROOMS: dict[int, dict] = {}
_pvp_user_room: dict[int, int] = {}
_pvp_cmd_last: dict[int, int] = {}
_pvp_seq = [0]


def hp_bar(v: int, mx: int, n: int = 10) -> str:
    full = max(0, min(n, round(n * v / mx))) if mx else 0
    return "▰" * full + "▱" * (n - full)


async def pvp_fighter(uid: int) -> dict:
    p = await game_player(uid)
    inv = await game_inventory(uid)
    combo = await game_combo_get(uid, inv)
    mast = await game_mastery_map(uid)
    k = await pool().fetchrow("SELECT username, full_name FROM known_users WHERE user_id=$1", uid)
    power = {}
    for slot, key in combo.items():
        power[slot] = (GD.FRUIT_POWER[GD.FRUIT_RARITY_OF[key]] + (1 if inv["fruit"].get(key) else 0)
                       if slot == "fruit" else GAME_POWER[slot].get(key, 1))
    return {"uid": uid, "name": mention(uid, k and k["username"], k and k["full_name"]),
            "side": p["side"] if p["side"] in SIDES else "pirate", "stat": p["stat"] if p["stat"] in GD.STAT_CHOICES else "fruit",
            "combo": combo, "power": power, "mast": {s: mast.get((s, key), 0) for s, key in combo.items()},
            "hp": GD.PVP_HP, "en": GD.PVP_ENERGY}


def pvp_hit(att: dict, act: str, rnd) -> tuple[int, str]:
    """Урон удара: сила предмета × статистика × мастери × разброс; крит 12%. Возвращает (урон, пометка)."""
    _cost, per, base0 = GD.PVP_ACTIONS[act]
    dmg = base0 + per * att["power"].get(act, 1)
    if act != "style":
        dmg *= 1.25 if att["stat"] == act else 0.6
    dmg *= 0.85 + 0.4 * att["mast"].get(act, 0) / GD.MASTERY_MAX
    dmg *= rnd.uniform(0.85, 1.15)
    note = ""
    if rnd.random() < 0.12:
        dmg *= 1.5
        note = " 💥 Крит!"
    return int(dmg), note


def pvp_text(room: dict, final: str | None = None) -> str:
    a, b = room["p"][room["a"]], room["p"][room["b"]]

    def row(f: dict) -> str:
        sq = SIDES[f["side"]][0]
        return (f"{sq} {f['name']}\n    ❤️ {hp_bar(f['hp'], GD.PVP_HP)} {thousands(max(0, f['hp']))} • "
                f"⚡ {thousands(f['en'])}")

    log = "\n".join(room["log"][-4:]) or "Бой начался!"
    out = f"{gi('pvp')} <b>PvP-бой #{room['id']}</b>\n{row(a)}\n{row(b)}\n<blockquote>{log}</blockquote>"
    if final:
        return out + "\n" + final
    turn = room["p"][room["turn"]]
    return out + f"\n➡️ Ходит: {turn['name']} (на ход {GD.PVP_TURN // 60} мин)"


def pvp_markup(room: dict) -> InlineKeyboardMarkup:
    f = room["p"][room["turn"]]
    rid = room["id"]
    cost = {k: v[0] for k, v in GD.PVP_ACTIONS.items()}

    def b(slot: str):
        key = f["combo"].get(slot)
        if not key:
            return None
        return btn(f"{game_item_name(slot, key)} ({cost[slot] // 100 / 10:g}к ⚡)", f"pv_a_{rid}_{slot}", icon_id=GI[slot])

    r1 = [x for x in (b("style"), b("fruit")) if x]
    r2 = [x for x in (b("sword"), b("weapon")) if x]
    return kb(r1, r2, [btn("⚡ Отдышаться", f"pv_a_{rid}_rest"), btn("🏳 Сдаться", f"pv_a_{rid}_ff", style="danger")])


async def pvp_edit(room: dict, text: str, markup=None) -> None:
    try:
        await B().edit_message_text(R(text), chat_id=room["chat"], message_id=room["msg"], reply_markup=markup)
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            LOG.warning("pvp edit: %s", exc)


def pvp_drop(rid: int) -> None:
    room = PVP_ROOMS.pop(rid, None)
    if room:
        for u in (room["a"], room.get("b")):
            if u and _pvp_user_room.get(u) == rid:
                _pvp_user_room.pop(u, None)


async def pvp_points(a: int, b: int) -> tuple[int, int, int]:
    """(действующие очки кулдауна пары, сырые очки, last)."""
    x, y = min(a, b), max(a, b)
    row = await pool().fetchrow("SELECT points, last FROM game_pvp_cd WHERE a=$1 AND b=$2", x, y)
    if not row:
        return 0, 0, 0
    eff = max(0, int(row["points"]) - (now_ts() - int(row["last"])) // GD.PVP_POINT_DECAY)
    return eff, int(row["points"]), int(row["last"])


PVP_WIN_MASTERY = (10, 50)   # победитель: мастери каждому предмету комбо
PVP_LOSE_MASTERY = (10, 20)  # проигравший: мастери каждому предмету комбо


async def pvp_finish(room: dict, winner: int, loser: int, reason: str) -> None:
    """Итоги боя: победитель получает Bounty/Honor, проигравший теряет; мастери — обоим всегда."""
    rid = room["id"]
    room["state"] = "done"
    pvp_drop(rid)
    W, L = room["p"][winner], room["p"][loser]
    eff, raw, last = await pvp_points(winner, loser)
    notify: dict[int, list[str]] = {}
    w_rep, l_rep = SIDES[W["side"]][2], SIDES[L["side"]][2]
    if eff >= GD.PVP_POINTS_MAX:
        nxt = last + GD.PVP_POINT_DECAY * (raw - eff + 1) - now_ts()
        reward_block = (f"⏳ Кулдаун пары <b>{eff}/{GD.PVP_POINTS_MAX}</b> — {w_rep}/{l_rep} не начисляются.\n"
                        f"Следующее очко спадёт через <b>{g_left(nxt)}</b>.")
        cd_line = f"{eff}/{GD.PVP_POINTS_MAX}"
    else:
        x, y = min(winner, loser), max(winner, loser)
        await pool().execute("INSERT INTO game_pvp_cd (a, b, points, last) VALUES ($1,$2,$3,$4) ON CONFLICT (a, b) "
                             "DO UPDATE SET points=EXCLUDED.points, last=EXCLUDED.last", x, y, eff + 1, now_ts())
        wcol, lcol = SIDES[W["side"]][3], SIDES[L["side"]][3]
        lrep = int(await pool().fetchval(f"SELECT {lcol} FROM game_players WHERE user_id=$1", loser) or 0)
        gain = max(25_000, min(300_000, lrep * 3 // 100))
        loss = gain // 2
        await pool().execute(f"UPDATE game_players SET {wcol}=LEAST({wcol}+$2::bigint, $3::bigint), streak=streak+1 "
                             "WHERE user_id=$1", winner, gain, GD.REP_MAX)
        await pool().execute(f"UPDATE game_players SET {lcol}=GREATEST({lcol}-$2::bigint, 0), streak=0 WHERE user_id=$1",
                             loser, loss)
        streak = int(await pool().fetchval("SELECT streak FROM game_players WHERE user_id=$1", winner) or 0)
        await game_set_max(winner, "pvp_best_streak", streak)
        await game_count(winner, "pvp_wins")
        for f in (W, L):
            await game_count(f["uid"], "pvp_games")
        reward_block = (f"{SIDES[W['side']][0]} {W['name']} получает <b>+{thousands(gain)} {w_rep}</b>\n"
                        f"{SIDES[L['side']][0]} {L['name']} теряет <b>−{thousands(loss)} {l_rep}</b>")
        notify[winner] = [f"🏆 Победа! <b>+{thousands(gain)} {w_rep}</b>"]
        notify[loser] = [f"💀 Поражение: <b>−{thousands(loss)} {l_rep}</b>"]
        if await ny_until() > now_ts() and random.random() * 100 < GD.PVP_DROP_CHANCE:
            for kind, key in GD.PVP_DROPS:  # один предмет на игрока: game_give вернёт True только в первый раз
                if await game_give(winner, kind, key):
                    notify[winner].append(f"⚔️ Выпало: <b>{esc(game_item_name(kind, key))}</b>")
        cd_line = f"{eff + 1}/{GD.PVP_POINTS_MAX}"
    # мастери предметам комбо — всегда (даже на кулдауне): победитель 10–50, проигравший 10–20
    mast_rows = []
    for f, rng, mark in ((W, PVP_WIN_MASTERY, "🏆"), (L, PVP_LOSE_MASTERY, "💀")):
        parts = []
        for slot, key in f["combo"].items():
            n = random.randint(*rng)
            try:
                total = await game_add_mastery(f["uid"], slot, key, n)
            except Exception:
                LOG.exception("pvp mastery %s %s %s", f["uid"], slot, key)
                continue
            parts.append(f"{GAME_DEFAULT_ICON[slot]} {esc(game_item_name(slot, key))} <b>+{n}</b> ({total}/{GD.MASTERY_MAX})")
        if parts:
            mast_rows.append(f"{mark} {f['name']}\n" + "\n".join("    " + x for x in parts))
            notify.setdefault(f["uid"], []).append("Мастери:\n" + "\n".join("    " + x for x in parts))
    stats = "\n".join(f"{'🏆' if f is W else '💀'} {f['name']}: ❤️ {thousands(max(0, f['hp']))} • "
                      f"урон {thousands(f.get('dealt', 0))} • ударов {f.get('hits', 0)}" for f in (W, L))
    text = (f"{gi('pvp')} <b>Итоги PvP-боя #{rid}</b>\n{PROFILE_SEP}\n"
            f"🏆 <b>Победитель:</b> {W['name']}\n💀 <b>Проигравший:</b> {L['name']}"
            + (f"\n<i>{esc(reason.strip('() '))}</i>" if reason.strip() else "")
            + f"\n{PROFILE_SEP}\n<b>Награда</b>\n<blockquote>{reward_block}</blockquote>\n"
            f"<b>Мастери</b> (победитель {PVP_WIN_MASTERY[0]}–{PVP_WIN_MASTERY[1]}, "
            f"проигравший {PVP_LOSE_MASTERY[0]}–{PVP_LOSE_MASTERY[1]} на каждый предмет комбо)\n"
            f"<blockquote>{chr(10).join(mast_rows) or '—'}</blockquote>\n"
            f"<b>Бой</b>\n<blockquote expandable>{stats}\n\n" + "\n".join(room["log"][-5:]) + "</blockquote>\n"
            f"{PROFILE_SEP}\nКулдаун пары: <b>{cd_line}</b>")
    await pvp_edit(room, text, None)
    for u in (winner, loser):
        ach = await game_check(u)
        if notify.get(u):
            await dm(u, f"{gi('pvp')} <b>Итоги PvP #{rid}</b>\n" + "\n".join(notify[u]))
        await game_notify(u, ach)


async def pvp_start(room: dict) -> None:
    room["p"] = {room["a"]: await pvp_fighter(room["a"]), room["b"]: await pvp_fighter(room["b"])}
    room["turn"] = random.choice([room["a"], room["b"]])
    room["state"] = "fight"
    room["last"] = now_ts()
    room["log"] = [f"🎲 Бот выбрал: первым ходит {room['p'][room['turn']]['name']}"]
    await pvp_edit(room, pvp_text(room), pvp_markup(room))


async def pvp_watch(rid: int) -> None:
    while rid in PVP_ROOMS:
        await asyncio.sleep(5)
        room = PVP_ROOMS.get(rid)
        if not room:
            return
        async with lock_for("pvp", rid):
            if rid not in PVP_ROOMS:
                return
            now = now_ts()
            if room["state"] == "wait" and now - room["created"] > GD.PVP_WAIT:
                pvp_drop(rid)
                why = "соперник не нажал «Готов»" if room.get("b") else "никто не присоединился"
                await pvp_edit(room, f"{gi('pvp')} <b>PvP-комната #{rid} закрыта</b>\nЗа 10 минут {why}.")
                return
            if room["state"] == "fight" and now - room["last"] > GD.PVP_TURN:
                loser = room["turn"]
                winner = room["b"] if loser == room["a"] else room["a"]
                await pvp_finish(room, winner, loser, "(у соперника вышло время хода)")
                return


@dp.message(F.text.regexp(r"(?i)^\s*!(пвп|pvp)\s*$"), F.chat.type.in_({"group", "supergroup"}))
async def pvp_cmd(msg: Message):
    user = msg.from_user
    if not user or user.is_bot or msg.sender_chat:
        return
    if msg.chat.id != await main_chat() or topic_of(msg) != thread(TOPICS["chat"]):
        await spam_notice(msg, f"({{8}})<code>!пвп</code> работает только в теме {link('Чат', LINKS['chat_topic'])}.")
        return
    if await rank_of(user.id) == 0:  # не прошёл «Я не бот» — как и с обычными сообщениями
        row = await user_row(user.id)
        if not (row and row["verified"]) and not await is_tg_admin(msg.chat.id, user.id):
            await autowarn_handler(msg)
            return
    uid, now = user.id, now_ts()
    if uid in _pvp_user_room:
        await reply(msg, "({8})Вы уже в PvP-комнате — сначала закончите бой.")
        return
    if uid != CREATOR_ID and now - _pvp_cmd_last.get(uid, 0) < GD.PVP_CMD_COOLDOWN:
        await reply(msg, f"({{8}})<code>!пвп</code> можно писать раз в 10 минут. Осталось: "
                         f"{g_left(GD.PVP_CMD_COOLDOWN - (now - _pvp_cmd_last[uid]))}.")
        return
    target = None
    rr = real_reply(msg)
    if rr and rr.from_user:
        t = rr.from_user
        if t.is_bot or t.id == uid:
            await reply(msg, "({8})Вызвать можно только другого игрока.")
            return
        if t.id in _pvp_user_room:
            await reply(msg, "({8})Этот игрок уже в бою.")
            return
        await remember_user(t)
        target = t
    _pvp_cmd_last[uid] = now
    _pvp_seq[0] += 1
    rid = int(f"{now % 100000}{_pvp_seq[0] % 100:02d}")
    await game_player(uid)
    me = mention(uid, user.username, user.full_name)
    room = {"id": rid, "chat": msg.chat.id, "a": uid, "b": target.id if target else None, "state": "wait",
            "created": now, "log": []}
    if target:
        await game_player(target.id)
        text = (f"{gi('pvp')} <b>PvP-вызов #{rid}</b>\n{me} вызывает на бой {mention(target.id, target.username, target.full_name)}!\n"
                f"<blockquote>Отказаться нельзя — нажмите «Готов». Если за 10 минут не нажать, вызов сгорит.</blockquote>")
        markup = kb([btn("Готов", f"pv_r_{rid}", icon_id=GI["ready"], style="success")])
        _pvp_user_room[target.id] = rid
    else:
        text = (f"{gi('pvp')} <b>PvP-комната #{rid}</b>\nСоздал: {me}\n"
                "<blockquote>Нужен второй игрок. Если за 10 минут никто не присоединится, комната закроется.</blockquote>")
        markup = kb([btn("⚔️ Принять бой", f"pv_j_{rid}", style="success")], [btn("Отменить", f"pv_x_{rid}")])
    sent = await msg.reply(R(text), reply_markup=markup)
    room["msg"] = sent.message_id
    PVP_ROOMS[rid] = room
    _pvp_user_room[uid] = rid
    spawn(pvp_watch(rid))


@dp.callback_query(F.data.regexp(r"^pv_[jrx]_\d+$"))
async def pvp_join(cb: CallbackQuery):
    _, act, rid = cb.data.split("_")
    rid, uid = int(rid), cb.from_user.id
    async with lock_for("pvp", rid):
        room = PVP_ROOMS.get(rid)
        if not room or room["state"] != "wait":
            await cb.answer("Комната уже закрыта.", show_alert=True)
            return
        if act == "x":
            if uid != room["a"] and uid != CREATOR_ID:
                await cb.answer("Отменить может только создатель комнаты.", show_alert=True)
                return
            pvp_drop(rid)
            await pvp_edit(room, f"{gi('pvp')} <b>PvP-комната #{rid} отменена.</b>")
            await cb.answer()
            return
        if act == "r":
            if uid != room["b"]:
                await cb.answer("Этот вызов не для вас.", show_alert=True)
                return
        else:
            if uid == room["a"]:
                await cb.answer("Это ваша комната — ждите соперника.", show_alert=True)
                return
            if uid in _pvp_user_room:
                await cb.answer("Вы уже в другой PvP-комнате.", show_alert=True)
                return
            await remember_user(cb.from_user)
            room["b"] = uid
            _pvp_user_room[uid] = rid
        await cb.answer("Бой начинается!")
        await pvp_start(room)


@dp.callback_query(F.data.regexp(r"^pv_a_\d+_(style|fruit|sword|weapon|rest|ff)$"))
async def pvp_act(cb: CallbackQuery):
    _, _, rid, act = cb.data.split("_", 3)
    rid, uid = int(rid), cb.from_user.id
    async with lock_for("pvp", rid):
        room = PVP_ROOMS.get(rid)
        if not room or room["state"] != "fight":
            await cb.answer("Бой уже закончен.", show_alert=True)
            return
        if uid not in (room["a"], room["b"]):
            await cb.answer("Вы не участник этого боя.", show_alert=True)
            return
        other = room["b"] if uid == room["a"] else room["a"]
        if act == "ff":
            await cb.answer("Вы сдались.")
            await pvp_finish(room, other, uid, "(соперник сдался)")
            return
        if uid != room["turn"]:
            await cb.answer("Сейчас ход соперника.", show_alert=True)
            return
        me, foe = room["p"][uid], room["p"][other]
        if act == "rest":
            gain = min(GD.PVP_REST, GD.PVP_ENERGY - me["en"])
            me["en"] += gain
            room["log"].append(f"⚡ {me['name']} отдышался: +{thousands(gain)} энергии")
        else:
            key = me["combo"].get(act)
            cost = GD.PVP_ACTIONS[act][0]
            if not key:
                await cb.answer("В комбо нет такого предмета.", show_alert=True)
                return
            if me["en"] < cost:
                await cb.answer(f"Не хватает энергии ({thousands(me['en'])}/{thousands(cost)}). Отдышитесь.", show_alert=True)
                return
            me["en"] -= cost
            if random.random() < 0.07:
                room["log"].append(f"💨 {foe['name']} увернулся от «{esc(game_item_name(act, key))}»!")
            else:
                dmg, note = pvp_hit(me, act, random)
                if not room.get("moves"):  # первый удар боя ослаблен — чтобы первый ход не решал исход
                    dmg, note = dmg // 2, note + " (первый удар ×0.5)"
                foe["hp"] -= dmg
                me["dealt"] = me.get("dealt", 0) + dmg
                me["hits"] = me.get("hits", 0) + 1
                room["log"].append(f"{GAME_DEFAULT_ICON[act]} {me['name']} — «{esc(game_item_name(act, key))}»: "
                                   f"−{thousands(dmg)}{note}")
        room["moves"] = room.get("moves", 0) + 1
        if foe["hp"] <= 0:
            foe["hp"] = 0
            room["log"].append(f"☠️ {foe['name']} повержен!")
            await cb.answer()
            await pvp_finish(room, uid, other, "")
            return
        room["turn"], room["last"] = other, now_ts()
        await cb.answer()
        await pvp_edit(room, pvp_text(room), pvp_markup(room))


# ---------- титулы (выбор в профиле) ----------
async def game_apply_tag(uid: int, title_key: str) -> None:
    """Тег участника в главном чате = выбранный титул (если Telegram/бот это поддерживают)."""
    chat = await main_chat()
    if not chat:
        return
    try:
        await _tg_call("setChatMemberTag", {"chat_id": chat, "user_id": uid,
                                            "tag": GD.TITLE_NAMES.get(title_key, "")[:16]})
    except Exception as exc:
        LOG.warning("тег участника не применён (%s): %s", uid, exc)


@dp.callback_query(F.data == "pset_title")
async def profile_title(cb: CallbackQuery):
    uid = cb.from_user.id
    p = await game_player(uid)
    keys = list((await game_inventory(uid))["title"])
    rows = [[btn(game_item_name("title", k), f"g_ts_{k}", style="success" if k == p["title"] else None)] for k in keys]
    text = ("({24})<b>Титул</b>\nВыбранный титул показывается в вашем теге в группе.\n"
            + ("Выберите титул:" if keys else "Титулов пока нет — получите их за достижения в «Мини играх»."))
    await edit(cb, text, kb(*rows, [btn("Снять титул", "g_ts_-")], [btn("({63}) Назад", "profile_edit")]))


@dp.callback_query(F.data.startswith("g_ts_"))
async def profile_title_set(cb: CallbackQuery):
    uid, key = cb.from_user.id, cb.data.removeprefix("g_ts_")
    if key != "-" and not await game_has(uid, "title", key):
        await cb.answer("Этого титула у вас нет.", show_alert=True)
        return
    await game_player(uid)
    await pool().execute("UPDATE game_players SET title=$2 WHERE user_id=$1", uid, "" if key == "-" else key)
    await game_apply_tag(uid, "" if key == "-" else key)
    await profile_title(cb)


# ---------- данные для профиля ----------
async def game_profile_data(uid: int) -> tuple[str, list[str], list[str]]:
    p = await pool().fetchrow("SELECT title FROM game_players WHERE user_id=$1", uid)
    inv = await game_inventory(uid)
    titles = [game_item_name("title", k) for k in inv["title"]]
    done = {r["key"] for r in await pool().fetch("SELECT key FROM game_ach WHERE user_id=$1", uid)}
    ach = [a["name"] for a in GD.ACHIEVEMENTS if a["key"] in done and not a["key"].startswith("tt_")]
    return (GD.TITLE_NAMES.get(p["title"], "") if p and p["title"] else ""), titles, ach


@dp.message(Command("gamegive"))
async def gamegive_cmd(msg: Message):
    """/gamegive ID вид ключ — выдать предмет игроку (создатель). Вид: fruit sword weapon style title."""
    if not msg.from_user or msg.from_user.id != CREATOR_ID:
        return
    a = command_args(msg)
    if len(a) != 3 or not a[0].lstrip("-").isdigit() or a[1] not in GAME_KINDS or a[2] not in GAME_NAME_MAP[a[1]]:
        await reply(msg, "Формат: <code>/gamegive ID вид ключ</code>\nвид: fruit, sword, weapon, style, title.")
        return
    uid = int(a[0])
    await game_player(uid)
    new = await game_give(uid, a[1], a[2])
    lines = await game_check(uid)
    await reply(msg, ("Выдано" if new else "Уже было") + f": {esc(game_item_name(a[1], a[2]))}")
    await game_notify(uid, lines)


# Автоварн — самым последним: он реагирует на любые групповые сообщения (поэтому !пвп зарегистрирован раньше).
dp.message.register(autowarn_handler, F.chat.type.in_({"group", "supergroup"}))


# ====================== /call — рассылка во все темы основного чата (кроме исключённых) ======================
class CallSt(StatesGroup):
    msg = State()


CALL_TOPICS = [  # (ключ из TOPICS, как называется в списке)
    ("announce", "Оповещения"), ("chat", "Чат"), ("sea_events", "Морские ивенты"), ("trades", "Трейды"),
    ("raids", "Рейды"), ("trials", "Триалы"), ("events", "Ивенты"),
]
# не рассылаем: добро пожаловать, сток, администрация, правила, купля-продажа, помощь, конкурсы, идеи/баги бота


@dp.message(Command("call"))
async def call_cmd(msg: Message, state: FSMContext):
    """/call — следующее сообщение (текст, фото, видео, премиум-эмодзи) уйдёт во все темы основного чата из списка."""
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    if not await main_chat():
        await reply(msg, "({8})Основной чат не привязан. Сначала привяжите его.")
        return
    await state.set_state(CallSt.msg)
    names = ", ".join(n for _, n in CALL_TOPICS)
    await reply(msg, f"({{61}})Пришлите сообщение для рассылки.\n<b>Куда уйдёт:</b> {names}.\n"
                     "Отмена — /cancel.")


@dp.message(CallSt.msg)
async def call_send(msg: Message, state: FSMContext):
    if (msg.text or "").startswith("/"):
        return  # команды обрабатываются отдельно (например /cancel)
    if not private_creator(msg):
        return
    chat = await main_chat()
    await state.clear()
    if not chat:
        await reply(msg, "({8})Основной чат не привязан.")
        return
    sent, failed = [], []
    for key, name in CALL_TOPICS:
        topic = TOPICS.get(key)
        try:
            await B().copy_message(chat, from_chat_id=msg.chat.id, message_id=msg.message_id,
                                   message_thread_id=thread(topic))
            sent.append(name)
        except Exception as exc:
            LOG.warning("/call: тема %s (%s) не получила сообщение: %s", name, topic, exc)
            failed.append(name)
        await asyncio.sleep(0.5)  # не упираться в лимиты Telegram
    text = f"({{20}})Отправлено: {len(sent)} из {len(CALL_TOPICS)}."
    if sent:
        text += "\nУспешно: " + ", ".join(sent)
    if failed:
        text += "\nНе отправлено: " + ", ".join(failed) + " (проверьте, что бот может писать в эти темы)."
    await reply(msg, text)


# ====================== /unbanburst — снять баны «лимит варнов», выданные за промежуток ======================
UNBANBURST_FROM = 1797102000  # 2026-12-12 ~19:00 UTC: начало ошибочной массовой выдачи
UNBANBURST_REASON = "лимит варнов"


@dp.message(Command("unbanburst"))
async def unbanburst_cmd(msg: Message):
    """/unbanburst — показать, сколько банов «лимит варнов» выдано с ошибочного момента.
    /unbanburst yes — снять их в основном чате. Только создатель, в личке."""
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    chat = await main_chat()
    if not chat:
        await reply(msg, "({8})Основной чат не привязан.")
        return
    rows = await pool().fetch(
        "SELECT DISTINCT user_id FROM ban_logs WHERE created_at >= $1 AND reason ILIKE $2",
        UNBANBURST_FROM, f"%{UNBANBURST_REASON}%")
    uids = [r["user_id"] for r in rows]
    if not (command_args(msg) or [""])[0].lower() == "yes":
        await reply(msg, f"({{61}})Найдено банов «{UNBANBURST_REASON}» с {UNBANBURST_FROM}: <b>{len(uids)}</b>.\n"
                         "Чтобы снять их все, отправьте <code>/unbanburst yes</code>.")
        return
    await reply(msg, f"({{61}})Снимаю {len(uids)} банов. Это займёт пару минут, по окончании пришлю итог.")
    done, failed = 0, []
    for uid in uids:
        try:
            await B().unban_chat_member(chat, uid, only_if_banned=True)
            done += 1
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            try:
                await B().unban_chat_member(chat, uid, only_if_banned=True)
                done += 1
            except Exception:
                failed.append(str(uid))
        except Exception as exc:
            LOG.warning("unbanburst: %s не разбанен: %s", uid, exc)
            failed.append(str(uid))
        await asyncio.sleep(0.3)
    text = f"({{20}})Готово: снято банов {done} из {len(uids)}."
    if failed:
        text += f"\nНе удалось ({len(failed)}): " + ", ".join(failed[:40])
    await reply(msg, text)


# ====================== /leavechat — бот выходит из указанного чата (снимает свои права там) ======================
@dp.message(Command("leavechat"))
async def leavechat_cmd(msg: Message):
    """/leavechat ID — бот выходит из чата с этим ID (все его права в нём исчезают).
    Нельзя применить к основному и текущему админ-чату. Только создатель, в личке."""
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    arg = (command_args(msg) or [""])[0].lstrip("-")
    if not arg.isdigit():
        await reply(msg, "Формат: <code>/leavechat ID</code> (ID чата, например -100…).")
        return
    chat_id = int(command_args(msg)[0])
    protected = {await main_chat(), await admin_chat()}
    if chat_id in protected:
        await reply(msg, "({8})Это основной или текущий админ-чат — выход из него запрещён.")
        return
    try:
        await B().leave_chat(chat_id)
        await reply(msg, f"({{20}})Бот вышел из чата {chat_id}. Его права там больше не действуют.")
    except Exception as exc:
        await reply(msg, f"({{8}})Не получилось выйти из {chat_id}: {esc(str(exc)[:200])}")


# ====================== статистика HuBBlox: ежедневно / еженедельно / ежемесячно ======================
async def stats_counts(start: int, end: int) -> dict:
    row = await pool().fetchrow(
        """SELECT (SELECT count(*) FROM warn_logs WHERE created_at>=$1 AND created_at<$2) AS warns,
                  (SELECT count(*) FROM ban_logs WHERE created_at>=$1 AND created_at<$2) AS bans,
                  (SELECT count(*) FROM unwarn_logs WHERE created_at>=$1 AND created_at<$2) AS unwarns,
                  (SELECT count(*) FROM unban_logs WHERE created_at>=$1 AND created_at<$2) AS unbans,
                  (SELECT count(DISTINCT user_id) FROM ban_logs WHERE created_at>=$1 AND created_at<$2) AS banned_users""",
        start, end)
    mods = await pool().fetch(
        """SELECT moderator_id, count(*) AS n FROM (
             SELECT moderator_id, created_at FROM warn_logs UNION ALL
             SELECT moderator_id, created_at FROM ban_logs) x
           WHERE created_at>=$1 AND created_at<$2 GROUP BY moderator_id ORDER BY n DESC LIMIT 5""", start, end)
    return {**dict(row), "mods": [(r["moderator_id"], r["n"]) for r in mods]}


async def stats_post(title: str, start: int, end: int) -> None:
    c = await stats_counts(start, end)
    mods = []
    for mid, n in c["mods"]:
        name = await pool().fetchval("SELECT COALESCE(username, full_name, '') FROM known_users WHERE user_id=$1", mid)
        mods.append(f"• {esc(name or str(mid))} — {n}")
    text = (f"📊 <b>{esc(title)}</b>\n<blockquote>"
            f"⚠️ Варнов выдано: <b>{c['warns']}</b>\n"
            f"⛔ Банов: <b>{c['bans']}</b> (уникальных участников: {c['banned_users']})\n"
            f"♻️ Снято варнов: <b>{c['unwarns']}</b>\n"
            f"✅ Разбанов: <b>{c['unbans']}</b>\n</blockquote>"
            f"<b>Самые активные модераторы:</b>\n" + ("\n".join(mods) or "—"))
    chat = await admin_chat()
    if chat:
        try:
            await B().send_message(chat, R(text), message_thread_id=thread(TOPICS["stats"]))
        except Exception:
            LOG.exception("статистика: не отправлена")


async def stats_loop() -> None:
    """Раз в минуту проверяет время по МСК: в 00:00 — отчёт за сутки, по понедельникам — за неделю, 1 числа — за месяц."""
    while True:
        try:
            now = datetime.now(MSK)
            if now.hour == 0 and now.minute < 5:
                day_start = datetime(now.year, now.month, now.day, tzinfo=MSK)
                prev_start = day_start - timedelta(days=1)
                k = f"stats_day_{prev_start.date()}"
                if not await get_config(k):
                    await stats_post(f"Отчёт за {prev_start:%d.%m.%Y}", int(prev_start.timestamp()), int(day_start.timestamp()))
                    await set_config(k, "1")
                if now.weekday() == 0:
                    week_start = day_start - timedelta(days=7)
                    k = f"stats_week_{week_start.date()}"
                    if not await get_config(k):
                        await stats_post(f"Отчёт за неделю {week_start:%d.%m} – {(day_start - timedelta(days=1)):%d.%m.%Y}",
                                         int(week_start.timestamp()), int(day_start.timestamp()))
                        await set_config(k, "1")
                if now.day == 1:
                    m_end = datetime(now.year, now.month, 1, tzinfo=MSK)
                    m_start = (m_end - timedelta(days=1)).replace(day=1)
                    k = f"stats_month_{m_start:%Y-%m}"
                    if not await get_config(k):
                        await stats_post(f"Отчёт за месяц {m_start:%m.%Y}", int(m_start.timestamp()), int(m_end.timestamp()))
                        await set_config(k, "1")
        except Exception:
            LOG.exception("stats_loop")
        await asyncio.sleep(60)


# ====================== исключения: ограниченные права, которые бот сам возвращает ======================
EXC_PERMS_KW = dict(
    can_send_messages=True, can_send_audios=True, can_send_documents=True, can_send_photos=True,
    can_send_videos=True, can_send_video_notes=True, can_send_voice_notes=True,
    can_send_polls=True, can_send_other_messages=True, can_add_web_page_previews=True,
    can_change_info=False, can_invite_users=True, can_pin_messages=False, can_manage_topics=False,
)


async def exc_users() -> set[int]:
    try:
        return {int(x) for x in json.loads(await get_config("exc_users") or "[]")}
    except ValueError:
        return set()


async def exc_save(users: set[int]) -> None:
    await set_config("exc_users", json.dumps(sorted(users)))


async def exc_apply(chat: int, uid: int) -> None:
    await B().restrict_chat_member(chat, uid, permissions=ChatPermissions(**EXC_PERMS_KW),
                                   use_independent_chat_permissions=True)


def exc_matches(perms) -> bool:
    """Совпадают ли текущие права участника с правилами исключения (только важные пункты)."""
    if perms is None:
        return False
    return all(getattr(perms, k, None) == v for k, v in EXC_PERMS_KW.items())


async def exc_enforce(update: ChatMemberUpdated) -> bool:
    """Если участника убрали из исключений вручную — бот возвращает ему нужные права. True — обработано."""
    uid = update.new_chat_member.user.id
    if uid not in await exc_users():
        return False
    chat = update.chat.id
    if update.new_chat_member.status in ("left", "kicked"):
        return False
    if update.new_chat_member.status == "restricted" and exc_matches(update.new_chat_member.permissions):
        return False  # уже как надо — не зацикливаемся
    if update.new_chat_member.status in ("administrator", "creator"):
        return False
    try:
        await exc_apply(chat, uid)
        LOG.info("исключения: права возвращены %s", uid)
    except Exception as exc:
        LOG.warning("исключения: не удалось вернуть права %s: %s", uid, exc)
    return True


@dp.message(Command("exc"))
async def exc_cmd(msg: Message):
    """/exc add ID | /exc remove ID | /exc — список. Можно ответом на сообщение участника. Только создатель."""
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    chat = await main_chat()
    if not chat:
        await reply(msg, "({8})Основной чат не привязан.")
        return
    args = command_args(msg)
    users = await exc_users()
    if not args:
        lines = [f"• <code>{u}</code>" for u in sorted(users)] or ["— пусто"]
        await reply(msg, "({61})<b>Исключения</b>\n" + "\n".join(lines) +
                         "\n\n<code>/exc add ID</code> • <code>/exc remove ID</code>")
        return
    action = args[0].lower()
    target = real_reply(msg).from_user.id if real_reply(msg) and real_reply(msg).from_user else None
    if len(args) > 1 and args[1].lstrip("-").isdigit():
        target = int(args[1])
    if target is None:
        await reply(msg, "({8})Укажите ID или ответьте на сообщение участника.")
        return
    if action == "add":
        users.add(target)
        await exc_save(users)
        try:
            await exc_apply(chat, target)
            await reply(msg, f"({{20}})<code>{target}</code> добавлен в исключения с правами: текст, медиа, добавление участников.")
        except Exception as exc:
            await reply(msg, f"({{8}})Добавлен в список, но Telegram не применил права: {esc(str(exc)[:200])}")
    elif action == "remove":
        users.discard(target)
        await exc_save(users)
        await reply(msg, f"({{20}})<code>{target}</code> убран из списка. Права в Telegram не меняю — настройте сами.")
    else:
        await reply(msg, "({8})Формат: /exc add ID, /exc remove ID или /exc.")


EXCALL_RUNNING = False


async def _excall_retry(factory, tries: int = 3):
    """Вызов Telegram API: если Telegram попросил подождать (лимит запросов), ждём и повторяем."""
    for attempt in range(tries):
        try:
            return await factory()
        except TelegramRetryAfter as exc:
            if attempt == tries - 1:
                raise
            await asyncio.sleep(exc.retry_after + 1)


async def exc_all_job(chat: int, candidates: list[int], report_chat: int) -> None:
    """Фон: проверяет, кто сейчас в основном чате, и выдаёт им исключения. Итог — создателю в личку."""
    global EXCALL_RUNNING
    present: list[int] = []
    skipped = failed = applied = 0
    users: set[int] = set()
    try:
        # 1. Кто из известных боту людей сейчас реально в чате
        for uid in candidates:
            try:
                member = await _excall_retry(lambda: B().get_chat_member(chat, uid))
            except TelegramBadRequest:
                skipped += 1  # такого в чате нет или аккаунт удалён
                await asyncio.sleep(0.05)
                continue
            except Exception:
                failed += 1
                await asyncio.sleep(0.05)
                continue
            if member.status == "member" or (member.status == "restricted" and member.is_member):
                present.append(uid)
            else:
                skipped += 1  # вышел, исключён, админ или создатель — их не ограничиваем
            await asyncio.sleep(0.05)

        # 2. Сохраняем весь список сразу, чтобы бот возвращал права, даже если выдача прервётся
        users = await exc_users()
        users.update(present)
        await exc_save(users)

        # 3. Выдаём права
        for uid in present:
            try:
                await _excall_retry(lambda: exc_apply(chat, uid))
                applied += 1
            except Exception as exc:
                failed += 1
                LOG.warning("excall: не удалось выдать права %s: %s", uid, exc)
            await asyncio.sleep(0.05)

        await B().send_message(report_chat, R(
            "({20})<b>/excall готово</b>\n"
            f"Добавлено в исключения: <b>{len(present)}</b>\n"
            f"Права выданы: <b>{applied}</b>\n"
            f"Пропущено (вышли, админы, создатель): <b>{skipped}</b>\n"
            f"Ошибок: <b>{failed}</b>\n"
            f"Всего в списке исключений: <b>{len(users)}</b>"))
    except Exception:
        LOG.exception("excall job")
        await B().send_message(report_chat, R("({8})/excall прервался с ошибкой. Подробности в логах Railway."))
    finally:
        EXCALL_RUNNING = False


@dp.message(Command("excall"))
async def excall_cmd(msg: Message):
    """/excall — всем участникам основного чата, которых знает бот, выдать права из исключений. Только создатель."""
    global EXCALL_RUNNING
    if not private_creator(msg):
        await reply(msg, "({15})Эта команда доступна только создателю и только в личке с ботом.")
        return
    chat = await main_chat()
    if not chat:
        await reply(msg, "({8})Основной чат не привязан.")
        return
    if EXCALL_RUNNING:
        await reply(msg, "({8})Массовая выдача уже идёт, дождитесь отчёта.")
        return
    bot_id = int(BOT_TOKEN.split(":")[0]) if ":" in BOT_TOKEN else None
    rows = await pool().fetch("SELECT user_id FROM known_users")
    candidates = sorted({int(r["user_id"]) for r in rows if int(r["user_id"]) != bot_id})
    if not candidates:
        await reply(msg, "({8})В базе бота пока нет ни одного пользователя.")
        return
    EXCALL_RUNNING = True
    await reply(msg, f"({{20}})Запускаю. Проверю {len(candidates)} пользователей из базы бота и выдам права тем, "
                     "кто сейчас в основном чате. Итог придёт сюда, в личку.")
    spawn(exc_all_job(chat, candidates, msg.chat.id))


async def main() -> None:
    global bot, BOT_USERNAME, _stock_task
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не задан в Railway Variables")
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL не задан в Railway Variables")
    try:
        props = DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True)
    except TypeError:  # старая версия aiogram
        props = DefaultBotProperties(parse_mode=ParseMode.HTML)
    bot = Bot(token=BOT_TOKEN, default=props)
    dp.message.outer_middleware(RememberMiddleware())
    dp.message.outer_middleware(SpamMiddleware())
    dp.callback_query.outer_middleware(RememberMiddleware())
    webapp_runner = None
    try:
        await init_db()
        await game_init()
        await refresh_icon_cache()
        me = await bot.get_me()
        BOT_USERNAME = me.username or BOT_USERNAME
        await bot.set_my_commands([
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="profile", description="Профиль"),
            BotCommand(command="appeal", description="Подать апелляцию"),
            BotCommand(command="report", description="Репорт (ответом на сообщение)"),
            BotCommand(command="cancel", description="Отменить действие"),
        ])
        if STOCK_ACCOUNTS:
            _stock_task = asyncio.create_task(stock_leader())
        else:
            LOG.info("STOCK_API_URL не задан — автосток выключен (работает ручная команда /stock)")
        spawn(applications_expiry_loop())
        spawn(publish_changelog())
        spawn(stats_loop())
        spawn(wiki_editors_load())
        webapp_runner = await webapp_start()
        try:
            await warns_migrate()
        except Exception:
            LOG.exception("warns migrate failed")
        spawn(warns_expiry_loop())
        try:
            await wiki_seed_if_empty()
        except Exception:
            LOG.exception("wiki seed failed")
        LOG.info("DuoSup %s запущен как @%s (id=%s)", BOT_VERSION, BOT_USERNAME, me.id)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if webapp_runner is not None:
            await webapp_runner.cleanup()
        if db is not None:
            await db.close()
        await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    asyncio.run(main())
