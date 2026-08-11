#!/usr/bin/env python3
"""«Что со мной не так» — самопроверка коуча одной командой.

Без неё каждый сбой у человека превращается в письмо владельцу пака.
Проверяет: рабочие файлы, конфиг и таймзону, целость метрик (дубли/битые строки),
разрешения Claude Code, защиту личных данных (.gitignore), закрыт ли вчерашний день.

  python3 tools/doctor.py          # отчёт человеку, код возврата 1 если есть поломки
  python3 tools/doctor.py --fix    # починить то, что чинится само (дубли, битые строки)
  python3 tools/doctor.py --hook   # одна строка для приветствия сессии (или тишина)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coachlib  # noqa: E402

REQUIRED_PERMISSIONS = ("tools/checkin.py", "tools/report.py", "tools/doctor.py")
WORKING_FILES = (
    ("state.md", "state.template.md"),
    ("goals.md", "goals.template.md"),
    ("core/profile.md", "core/profile.template.md"),
)


def coach_root() -> Path:
    override = os.environ.get("COACH_ROOT")
    return Path(override) if override else Path(__file__).resolve().parents[1]


class Report:
    def __init__(self):
        self.lines = []
        self.errors = 0

    def ok(self, text):
        self.lines.append(f"✅ {text}")

    def warn(self, text):
        self.lines.append(f"⚠️  {text}")

    def fail(self, text):
        self.lines.append(f"❌ {text}")
        self.errors += 1

    def show(self):
        print("\n".join(self.lines))


def check_config(root: Path, rep: Report) -> dict:
    path = root / "config.json"
    if not path.exists():
        rep.warn("config.json нет — беру время системы и откат суток в 05:00. Установщик его создаёт.")
        return {"tz": None, "day_rollover": "05:00"}
    try:
        cfg = coachlib.load_config(root)
    except coachlib.ValidationError as exc:
        rep.fail(str(exc))
        return {"tz": None, "day_rollover": "05:00"}
    tz = cfg.get("tz")
    if tz:
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(tz)
            rep.ok(f"таймзона {tz}, сутки переключаются в {cfg.get('day_rollover', '05:00')}")
        except Exception:
            rep.warn(f"таймзону {tz} система не знает — считаю по системному времени")
    else:
        rep.warn("таймзона не задана — считаю по системному времени")
    return cfg


def check_working_files(root: Path, rep: Report):
    missing = [name for name, template in WORKING_FILES if (root / template).exists() and not (root / name).exists()]
    if missing:
        rep.fail("нет рабочих файлов: " + ", ".join(missing) + " — запусти установщик: bash scripts/install.sh")
    elif any((root / template).exists() for _, template in WORKING_FILES):
        rep.ok("рабочие файлы на месте")


def check_metrics(root: Path, store: coachlib.Store, rep: Report, fix: bool):
    files = list((root / "tracking").glob("metrics-[0-9][0-9][0-9][0-9].jsonl")) if (root / "tracking").exists() else []
    if not files:
        rep.warn("файла метрик ещё нет — он появится с первым чеком")
        return
    if store.broken:
        if fix:
            rep.warn(f"не разобрал строк: {len(store.broken)} — убрал в карантин *.jsonl.broken, данные не потеряны")
        else:
            rep.fail(f"не разобрал строк: {len(store.broken)} — почини командой: python3 tools/doctor.py --fix")
    if store.duplicates_merged:
        if fix:
            rep.warn(f"дубли строк на одну дату: {store.duplicates_merged} — свёл в одну")
        else:
            rep.fail(
                f"дубли строк на одну дату: {store.duplicates_merged} — почини командой: python3 tools/doctor.py --fix"
            )
    bad = []
    for row in store.rows:
        try:
            coachlib.validate(row)
        except coachlib.ValidationError as exc:
            bad.append(f"{row.get('date')}: {exc}")
    if bad:
        rep.fail("строки со значениями вне схемы: " + "; ".join(bad[:3]))
    if not store.broken and not store.duplicates_merged and not bad:
        if store.rows:
            rep.ok(f"метрики целы: {len(store.rows)} строк, по одной на дату")
        else:
            rep.ok("файл метрик готов, записей пока нет — появятся с первым чеком")


def check_permissions(root: Path, rep: Report):
    path = root / ".claude" / "settings.json"
    if not path.exists():
        rep.fail("нет .claude/settings.json — разрешения не встали, скрипты будут спрашивать доступ каждый вечер")
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        rep.fail(f".claude/settings.json битый: {exc}")
        return
    allow = " ".join(data.get("permissions", {}).get("allow", []))
    missing = [name for name in REQUIRED_PERMISSIONS if name not in allow]
    if missing:
        rep.fail("в .claude/settings.json нет разрешений на: " + ", ".join(missing))
    else:
        rep.ok("разрешения на скрипты стоят — доступ каждый вечер не спрашивается")


def check_privacy(root: Path, rep: Report):
    path = root / ".gitignore"
    if not path.exists():
        rep.fail("нет .gitignore коуча — твои записи могут уехать в git. Верни его: bash scripts/install.sh")
        return
    text = path.read_text(encoding="utf-8")
    missing = []
    if "metrics-20" not in text:
        missing.append("метрики")
    if "tracking/daily" not in text:
        missing.append("дневник")
    if missing:
        rep.fail(".gitignore не закрывает: " + ", ".join(missing) + " — записи могут уехать в git")
    else:
        rep.ok(".gitignore на месте — записи остаются на твоём диске")


def check_rhythm(store: coachlib.Store, today, rep: Report):
    yesterday = today - timedelta(days=1)
    streak = coachlib.streak(store.rows, today)
    best = coachlib.best_streak(store.rows)
    if not store.rows:
        rep.ok("истории пока нет — начнём с первого вечернего чека")
        return
    if store.get(today):
        rep.ok(f"сегодня ({today.isoformat()}) закрыт")
    elif store.get(yesterday):
        rep.ok(f"вчера ({yesterday.isoformat()}) закрыт, сегодня ещё впереди")
    else:
        rep.warn(f"вечер за {yesterday.isoformat()} не закрыт — скажи «вечерний чек», доберём")
    rep.ok(f"стрик {streak}, лучший {best}")


def hook_line(store: coachlib.Store, today) -> str:
    """Одна строка на входе в сессию. День закрыт или истории ещё нет — молчим."""
    if not store.rows or store.get(today):
        return ""
    yesterday = today - timedelta(days=1)
    if store.get(yesterday):
        return ""
    streak = coachlib.streak(store.rows, today)
    return f"[коуч] вечер за {yesterday.isoformat()} не закрыт · стрик {streak}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Самопроверка коуча.")
    p.add_argument("--fix", action="store_true", help="починить дубли и битые строки")
    p.add_argument("--hook", action="store_true", help="одна строка для приветствия сессии")
    args = p.parse_args(argv)

    root = coach_root()
    cfg = coachlib.load_config(root) if (root / "config.json").exists() else {"tz": None, "day_rollover": "05:00"}
    today = coachlib.logical_date(coachlib.now(cfg), coachlib.rollover_hour(cfg))
    store = coachlib.Store(root)

    if args.hook:
        line = hook_line(store, today)
        if line:
            print(line)
        return 0

    rep = Report()
    version = sys.version_info
    if version < (3, 9):
        rep.fail(f"нужен Python 3.9+, у тебя {version.major}.{version.minor}")
    else:
        rep.ok(f"Python {version.major}.{version.minor}")

    check_config(root, rep)
    check_working_files(root, rep)

    if args.fix and (store.broken or store.duplicates_merged):
        check_metrics(root, store, rep, fix=True)
        store.save()
    else:
        check_metrics(root, store, rep, fix=False)

    check_permissions(root, rep)
    check_privacy(root, rep)
    check_rhythm(store, today, rep)
    rep.show()
    return 1 if rep.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
