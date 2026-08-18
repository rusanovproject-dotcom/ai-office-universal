"""Ядро гарантий коуча: логический день, запись метрик, стрик, Заряд, недельная динамика.

Здесь живёт всё, что НЕ должно зависеть от того, вспомнила ли модель.
Правила — `tracking/metrics-schema.md` и `tracking/procedures.md`; этот файл их исполняет.

Зависимостей нет: только стандартная библиотека Python 3.9+.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA_VERSION = 2
DEFAULT_ROLLOVER_HOUR = 5
DEFAULT_SLEEP_PEAK = 8.0

BAR_LEVELS = "▁▂▃▄▅▆▇█"
BLANK = " "

# Порядок полей в строке — чтобы файл читался глазами одинаково каждый день.
FIELD_ORDER = [
    "v",
    "date",
    "day_score",
    "check_done",
    "tasks_planned",
    "tasks_done",
    "day_type",
    "energy",
    "stress",
    "focus",
    "blocker",
    "bedtime",
    "wake",
    "sleep_h",
    "workout",
    "anxiety",
    "meaning",
    "rested",
    "charge",
]

CHECK_DONE_VALUES = ("full", "min", "none")
DAY_TYPE_VALUES = ("normal", "rest", "freeze")
BLOCKER_MAX = 300

# поле → (тип, минимум, максимум)
NUMERIC_FIELDS = {
    "day_score": (int, 1, 10),
    "energy": (int, 0, 10),
    "stress": (int, 0, 10),
    "focus": (int, 0, 10),
    "anxiety": (int, 1, 10),
    "meaning": (int, 1, 10),
    "rested": (int, 0, 10),
    "tasks_planned": (int, 0, 3),
    "tasks_done": (int, 0, 3),
    "workout": (int, 0, 1),
    "sleep_h": (float, 0, 24),
}

TIME_FIELDS = ("bedtime", "wake")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(ValueError):
    """Поле не проходит схему — пишем понятную человеку причину, а не трассировку."""


# --------------------------------------------------------------------------------------
# Два корня: фундамент и личное
# --------------------------------------------------------------------------------------
#
# Фундамент (`pack_root`) — душа, роутер, навыки, скрипты, шаблоны. Обновление перезаписывает
# его целиком. Личное (`me_root`) — всё, во что коуч пишет по ходу жизни человека; обновление
# сюда не заходит НИКОГДА. Граница держится путём, а не аккуратностью: один путь — одна граница
# (принцип 7 конституции; инцидент /update-office снёс людям правки ровно потому, что
# граница держалась прозой).


def pack_root() -> Path:
    """Корень фундамента: шаблоны, скрипты, разрешения. `COACH_ROOT` перебивает — для тестов."""
    override = os.environ.get("COACH_ROOT")
    # resolve() обязателен: относительный путь в переменной сделал бы корень зависимым от
    # того, из какой папки запущен скрипт — два разных файла метрик и прыгающий стрик.
    return Path(override).expanduser().resolve() if override else Path(__file__).resolve().parents[1]


def me_root() -> Path:
    """Корень личного. `COACH_ME` перебивает — личное можно держать вообще вне пака."""
    override = os.environ.get("COACH_ME")
    return Path(override).expanduser().resolve() if override else pack_root() / "me"


# Рабочие файлы человека: где лежит шаблон в фундаменте → куда встаёт рабочая копия в личном.
# Один список на весь пак: по нему разворачивает установщик и по нему же проверяет doctor —
# иначе они разъезжаются молча (шаблон переименовали, установщик знает, доктор нет).
WORKING_FILES = (
    ("state.template.md", "state.md"),
    ("overrides.template.md", "overrides.md"),
    ("goals.template.md", "business/goals.md"),
    ("open-loops.template.md", "business/open-loops.md"),
    ("decisions.template.md", "business/decisions.md"),
    ("commitments.template.md", "business/commitments.md"),
    ("core/profile.template.md", "personal/core/profile.md"),
    ("core/drives.template.md", "personal/core/drives.md"),
    ("core/history.template.md", "personal/core/history.md"),
    ("core/people.template.md", "personal/core/people.md"),
    ("core/what-works.template.md", "personal/core/what-works.md"),
    ("patterns/energy.template.md", "personal/patterns/energy.md"),
    ("patterns/productivity.template.md", "personal/patterns/productivity.md"),
    ("patterns/procrastination.template.md", "personal/patterns/procrastination.md"),
)

# Каталоги дерева `me/` (ARCHITECTURE §«Дерево путей человека»). Пустые тоже нужны:
# коуч должен видеть, куда класть, до того как там что-то появилось.
ME_DIRS = (
    "business/projects-notes",
    "data",
    "personal/core",
    "personal/patterns",
    "personal/diary",
    "inbox/transcripts",
    "tracking/daily",
    "weekly",
    "monthly",
    # Свёрнутое сырьё — это тексты дней человека. Держим внутри границы, а не в корне пака:
    # снаружи его закрывало отдельное правило, а правило, живущее отдельно, однажды снимут.
    "_archive",
)

def legacy_personal(pack: Path) -> list:
    """Личные файлы, оставшиеся в КОРНЕ пака от раскладки до разделения корней.

    Считаем по факту на диске, а не по списку известных имён. Короткий список уже показал
    свою цену: инстанс, где человек делал только вечерние чеки (в корне лежат одни
    `tracking/metrics-*.jsonl`), не попадал ни под одно имя — и обновление тихо подсовывало
    коучу пустую историю. Стрик со ста днями превращался в ноль, а самопроверка говорила
    «истории пока нет, начнём с первого вечернего чека».
    """
    found = []
    for _, dest in WORKING_FILES:
        # `personal/core/profile.md` в новой раскладке — это `core/profile.md` в старой
        old = dest.split("/")[-1] if dest.startswith("personal/") else dest.split("/")[-1]
        prefix = ""
        if dest.startswith("personal/core/"):
            prefix = "core/"
        elif dest.startswith("personal/patterns/"):
            prefix = "patterns/"
        candidate = pack / (prefix + old)
        if candidate.is_file():
            found.append(prefix + old)
    for pattern in ("tracking/metrics-[0-9][0-9][0-9][0-9].jsonl", "tracking/daily/*",
                    "weekly/[0-9]*", "monthly/[0-9]*", "_archive/*"):
        for path in sorted(pack.glob(pattern)):
            if path.name in ("TEMPLATE.md", ".gitkeep"):
                continue
            found.append(str(path.relative_to(pack)))
    if (pack / "config.json").is_file():
        found.append("config.json")
    return found


# --------------------------------------------------------------------------------------
# Конфиг и логический день
# --------------------------------------------------------------------------------------


def load_config(root: Path) -> dict:
    """Читает config.json коуча. Нет файла или файл битый — дефолты плюс пометка об ошибке.

    Никогда не бросает: конфиг не должен ронять ни запись дня, ни доктора, который обязан
    объяснить человеку, что с конфигом не так.
    """
    cfg = {"tz": None, "day_rollover": "05:00"}
    path = Path(root) / "config.json"
    if not path.exists():
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        cfg["_error"] = f"config.json не читается ({exc}) — беру настройки по умолчанию"
        return cfg
    if not isinstance(data, dict):
        cfg["_error"] = "config.json не похож на настройки (ожидался объект) — беру по умолчанию"
        return cfg
    cfg.update(data)
    return cfg


def rollover_hour(cfg: dict) -> int:
    raw = str(cfg.get("day_rollover") or "05:00")
    try:
        return int(raw.split(":")[0])
    except ValueError:
        return DEFAULT_ROLLOVER_HOUR


def now(cfg: dict | None = None) -> datetime:
    """Текущее время в таймзоне коуча. COACH_NOW (ISO) перебивает — для тестов и прогонов."""
    forced = os.environ.get("COACH_NOW")
    if forced:
        return datetime.fromisoformat(forced)
    tz_name = (cfg or {}).get("tz")
    if tz_name:
        try:
            from zoneinfo import ZoneInfo

            return datetime.now(ZoneInfo(tz_name)).replace(tzinfo=None)
        except Exception:  # нет tzdata (частый случай на Windows) — берём системное время
            pass
    return datetime.now()


def logical_date(moment: datetime, hour: int = DEFAULT_ROLLOVER_HOUR) -> date:
    """Сутки переключаются в `hour`: чек в 01:30 относится ко вчерашней дате."""
    day = moment.date()
    if moment.hour < hour:
        day -= timedelta(days=1)
    return day


# --------------------------------------------------------------------------------------
# Валидация
# --------------------------------------------------------------------------------------


def validate(fields: dict) -> None:
    for key, value in fields.items():
        if value is None:
            continue
        if key in NUMERIC_FIELDS:
            kind, low, high = NUMERIC_FIELDS[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValidationError(f"{key}: ожидалось число, пришло {value!r}")
            if kind is int and float(value) != int(value):
                raise ValidationError(f"{key}: ожидалось целое, пришло {value!r}")
            if not (low <= float(value) <= high):
                raise ValidationError(f"{key}: {value} вне диапазона {low}-{high}")
        elif key == "check_done":
            if value not in CHECK_DONE_VALUES:
                raise ValidationError(f"check_done: {value!r}, допустимо {CHECK_DONE_VALUES}")
        elif key == "day_type":
            if value not in DAY_TYPE_VALUES:
                raise ValidationError(f"day_type: {value!r}, допустимо {DAY_TYPE_VALUES}")
        elif key in TIME_FIELDS:
            if not (isinstance(value, str) and TIME_RE.match(value)):
                raise ValidationError(f"{key}: ожидалось время ЧЧ:ММ, пришло {value!r}")
        elif key == "blocker":
            if not isinstance(value, str):
                raise ValidationError("blocker: ожидался текст")
            if len(value) > BLOCKER_MAX:
                raise ValidationError(f"blocker: длиннее {BLOCKER_MAX} символов — это не метрика, а дневник")
        elif key == "date":
            if not (isinstance(value, str) and DATE_RE.match(value)):
                raise ValidationError(f"date: ожидалось ГГГГ-ММ-ДД, пришло {value!r}")


# --------------------------------------------------------------------------------------
# Заряд
# --------------------------------------------------------------------------------------


def sleep_score(hours: float, peak: float = DEFAULT_SLEEP_PEAK) -> float:
    """Часы сна → балл 0-10. Недосып бьёт сильнее пересыпа (metrics-schema.md)."""
    if hours is None:
        return None
    if hours < peak:
        value = 10 - (peak - hours) * 1.6
    else:
        value = 10 - (hours - peak) * 0.8
    return max(0.0, min(10.0, round(value, 4)))


def charge(row: dict, peak: float = DEFAULT_SLEEP_PEAK):
    """Заряд дня → (значение 0-10 либо None, признак «прикидка»).

    Полная формула — пять равных компонентов. Нет части данных — считаем по доступным
    и честно помечаем прикидкой, ложной точности не выдаём.
    """
    parts = []
    for field in ("day_score", "energy", "focus"):
        value = row.get(field)
        if value is not None:
            parts.append(float(value))
    if row.get("stress") is not None:
        parts.append(10.0 - float(row["stress"]))
    full = 4
    if row.get("sleep_h") is not None:
        parts.append(sleep_score(float(row["sleep_h"]), peak))
        full = 5
    if not parts:
        return None, True
    value = round(sum(parts) / len(parts), 2)
    return value, len(parts) != 5 or full != 5


# --------------------------------------------------------------------------------------
# Хранилище метрик
# --------------------------------------------------------------------------------------


SNAPSHOT_KEEP = 7


def snapshot(path: Path, tracking: Path, tag: str = "") -> Path:
    """Снимок файла ПЕРЕД перезаписью. Слот не один: иначе второй чек затирает единственный откат.

    Имя — `metrics-YYYY.jsonl.bak.<время>`, старые чистятся, остаётся последние SNAPSHOT_KEEP.
    """
    stamp = now().strftime("%Y%m%d-%H%M%S")
    suffix = f".bak.{stamp}{('-' + tag) if tag else ''}"
    target = tracking / (path.name + suffix)
    counter = 0
    while target.exists():  # два сохранения в одну секунду
        counter += 1
        target = tracking / f"{path.name}{suffix}-{counter}"
    target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")

    old = sorted(tracking.glob(path.name + ".bak.*"))
    for extra in old[:-SNAPSHOT_KEEP]:
        try:
            extra.unlink()
        except OSError:
            pass
    return target


def snapshots(tracking: Path, name: str) -> list:
    """Снимки от свежего к старому."""
    return sorted(tracking.glob(name + ".bak.*"), reverse=True)


def merge_rows(rows: list) -> dict:
    """Сводит несколько строк одной даты в одну: позднее значение перекрывает раннее."""
    merged: dict = {}
    for row in rows:
        for key, value in row.items():
            if value is None and key in merged:
                merged[key] = None
            elif value is not None:
                merged[key] = value
    return merged


def order_row(row: dict) -> dict:
    ordered = {key: row[key] for key in FIELD_ORDER if key in row}
    for key in row:
        if key not in ordered:
            ordered[key] = row[key]
    return ordered


class Store:
    """Строки метрик всех годов сразу: читает `tracking/metrics-YYYY.jsonl`, пишет по годам."""

    def __init__(self, root: Path, sleep_peak: float = DEFAULT_SLEEP_PEAK):
        self.root = Path(root)
        self.tracking = self.root / "tracking"
        self.sleep_peak = sleep_peak
        self.broken: list = []  # (year, номер строки, сырой текст)
        self.duplicates_merged = 0
        self._by_date: dict = {}
        self._dirty_years: set = set()
        self._load()

    # ---------- чтение ----------

    def _files(self):
        if not self.tracking.exists():
            return []
        return sorted(self.tracking.glob("metrics-[0-9][0-9][0-9][0-9].jsonl"))

    def _load(self):
        buckets: dict = {}
        for path in self._files():
            year = int(path.stem.split("-")[-1])
            for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw)
                    if not isinstance(row, dict) or not row.get("date"):
                        raise ValueError("нет поля date")
                except (json.JSONDecodeError, ValueError):
                    self.broken.append((year, lineno, raw))
                    self._dirty_years.add(year)
                    continue
                buckets.setdefault(row["date"], []).append(row)
        for day, rows in buckets.items():
            if len(rows) > 1:
                self.duplicates_merged += len(rows) - 1
                self._dirty_years.add(int(day[:4]))
            self._by_date[day] = merge_rows(rows)

    # ---------- доступ ----------

    @property
    def rows(self) -> list:
        return [self._by_date[key] for key in sorted(self._by_date)]

    def get(self, day) -> dict | None:
        return self._by_date.get(day if isinstance(day, str) else day.isoformat())

    # ---------- запись ----------

    def upsert(self, day, fields: dict) -> dict:
        day = day if isinstance(day, str) else day.isoformat()
        validate({"date": day})
        validate(fields)
        row = self._by_date.get(day) or {"v": SCHEMA_VERSION, "date": day}
        row.setdefault("v", SCHEMA_VERSION)
        row["date"] = day
        for key, value in fields.items():
            row[key] = value
        value, _ = charge(row, self.sleep_peak)
        if value is None:
            row.pop("charge", None)
        else:
            row["charge"] = value
        self._by_date[day] = row
        self._dirty_years.add(int(day[:4]))
        return row

    def save(self):
        self.tracking.mkdir(parents=True, exist_ok=True)
        years = set(self._dirty_years)
        for day in self._by_date:
            years.add(int(day[:4]))
        for year in sorted(years):
            path = self.tracking / f"metrics-{year}.jsonl"
            rows = [self._by_date[key] for key in sorted(self._by_date) if key.startswith(str(year))]
            payload = "".join(json.dumps(order_row(r), ensure_ascii=False) + "\n" for r in rows)
            if path.exists():
                if path.read_text(encoding="utf-8") == payload:
                    continue
                snapshot(path, self.tracking)
            tmp = path.with_suffix(".jsonl.tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
        self._quarantine_broken()
        self._dirty_years.clear()

    def _quarantine_broken(self):
        if not self.broken:
            return
        by_year: dict = {}
        for year, lineno, raw in self.broken:
            by_year.setdefault(year, []).append((lineno, raw))
        stamp = now().isoformat(timespec="seconds")
        for year, items in by_year.items():
            path = self.tracking / f"metrics-{year}.jsonl.broken"
            with path.open("a", encoding="utf-8") as fh:
                for lineno, raw in items:
                    fh.write(f"# {stamp} строка {lineno} не разобрана\n{raw}\n")
        self.broken = []


# --------------------------------------------------------------------------------------
# Стрик (алгоритм — tracking/procedures.md)
# --------------------------------------------------------------------------------------


def day_state(row: dict) -> str:
    """Состояние дня по строке. Порядок проверок: сначала `day_type`, потом `check_done`.

    · `closed` — чек сделан (или это осознанный отдых): +1 к цепи;
    · `bridge` — заморозка: цепь не рвёт, но и не прибавляет;
    · `empty`  — человек ЯВНО отметил день пустым (`check_done: none`): цепь рвётся;
    · `open`   — строка есть, но чек не закрыт. Так выглядит день, куда утро записало сон.
                 Это не «пустой день», а «день ещё идёт»: сегодня — норма, в прошлом — пропуск.
    """
    day_type = row.get("day_type")
    if day_type == "freeze":
        return "bridge"
    if day_type == "rest":
        return "closed"
    check_done = row.get("check_done")
    if check_done in ("full", "min"):
        return "closed"
    if check_done == "none":
        return "empty"
    return "open"


def is_closed(row) -> bool:
    """Закрыт ли день. «Строка есть» этого НЕ означает — иначе утренний сон «закрывает» вечер."""
    if not row:
        return False
    return day_state(row) in ("closed", "bridge")


def streak(rows: list, today: date) -> int:
    index = {row["date"]: row for row in rows}
    cursor = today
    today_row = index.get(today.isoformat())
    today_state = day_state(today_row) if today_row else "missing"
    if today_state == "empty":
        return 0  # человек сам отметил сегодня пустым — это его слово, не пропуск
    if today_state in ("missing", "open"):
        cursor -= timedelta(days=1)  # grace: день ещё не закрыт, это не разрыв
    count = 0
    while True:
        row = index.get(cursor.isoformat())
        if row is None:
            break
        state = day_state(row)
        if state in ("empty", "open"):
            break  # прошлый день без закрытого чека рвёт цепь так же, как пропуск
        if state == "closed":
            count += 1
        cursor -= timedelta(days=1)
    return count


def _norm_blocker(text) -> str:
    if not isinstance(text, str):
        return ""
    return " ".join(text.lower().replace("ё", "е").strip(" .!,;:").split())


def blocker_repeat(rows: list, today: date) -> int:
    """Сколько дней подряд (включая сегодня) звучит ОДИН и тот же затык.

    3 и больше — повод назвать паттерн вслух. Заморозка перешагивается (человек в паузе,
    а не сменил затык), пропущенный день цепь рвёт.
    """
    index = {row["date"]: row for row in rows}
    today_row = index.get(today.isoformat())
    current = _norm_blocker((today_row or {}).get("blocker"))
    if not current:
        return 0
    count = 1  # сегодняшний день назван выше, он в счёте всегда — даже если это заморозка
    cursor = today - timedelta(days=1)
    while True:
        row = index.get(cursor.isoformat())
        if row is None:
            break
        if row.get("day_type") == "freeze" and not _norm_blocker(row.get("blocker")):
            cursor -= timedelta(days=1)  # пауза без затыка перешагивается, цепь не рвётся
            continue
        if _norm_blocker(row.get("blocker")) != current:
            break
        count += 1
        cursor -= timedelta(days=1)
    return count


def best_streak(rows: list) -> int:
    if not rows:
        return 0
    index = {row["date"]: row for row in rows}
    days = sorted(date.fromisoformat(key) for key in index)
    best = 0
    current = 0
    cursor = days[0]
    last = days[-1]
    while cursor <= last:
        row = index.get(cursor.isoformat())
        if row is None:
            current = 0
        else:
            state = day_state(row)
            if state in ("empty", "open"):
                current = 0
            elif state == "closed":
                current += 1
        best = max(best, current)
        cursor += timedelta(days=1)
    return best


# --------------------------------------------------------------------------------------
# Недельная динамика
# --------------------------------------------------------------------------------------


def week_dates(day: date) -> list:
    monday = day - timedelta(days=day.weekday())
    return [monday + timedelta(days=i) for i in range(7)]


def _bar(value: float) -> str:
    idx = int(round(max(0.0, min(10.0, value)) / 10 * (len(BAR_LEVELS) - 1)))
    return BAR_LEVELS[idx]


def _avg(values: list):
    return round(sum(values) / len(values), 2) if values else None


def week_bars(rows: list, day: date, field: str = "day_score") -> dict:
    """Семь столбиков пн→вс. Пропуск — пробел (ноль соврал бы), среднее — по покрытию."""
    index = {row["date"]: row for row in rows}
    days = week_dates(day)
    cells, values, per_day = [], [], []
    for d in days:
        row = index.get(d.isoformat())
        value = row.get(field) if row else None
        if value is None:
            cells.append(BLANK)
            per_day.append(None)
        else:
            cells.append(_bar(float(value)))
            values.append(float(value))
            per_day.append(float(value))
    average = _avg(values) if len(values) >= 2 else None

    prev_days = week_dates(days[0] - timedelta(days=7))
    prev_values = [
        float(index[d.isoformat()][field])
        for d in prev_days
        if index.get(d.isoformat()) and index[d.isoformat()].get(field) is not None
    ]
    prev_average = _avg(prev_values) if len(prev_values) >= 2 else None
    delta = round(average - prev_average, 2) if (average is not None and prev_average is not None) else None

    return {
        "cells": cells,
        "line": "".join(cells),
        "days": days,
        "values": per_day,
        "coverage": len(values),
        "average": average,
        "previous_average": prev_average,
        "delta": delta,
    }
