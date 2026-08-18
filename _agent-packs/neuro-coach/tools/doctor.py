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
    cfg = coachlib.load_config(root)
    if cfg.get("_error"):
        rep.fail(cfg["_error"] + ". Почини файл или удали его и запусти: bash scripts/install.sh")
        return cfg
    tz = cfg.get("tz")
    if not tz:
        rep.warn("таймзона не задана — считаю по системному времени")
        return cfg
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(tz)
    except Exception:
        rep.warn(f"таймзону {tz} система не знает — считаю по системному времени")
        return cfg

    # Машина может стоять в UTC (сервер) или человек мог переехать — сверяем реальный сдвиг.
    from datetime import datetime as _dt

    system_offset = _dt.now().astimezone().utcoffset()
    coach_offset = _dt.now(zone).utcoffset()
    hours = 0
    if system_offset is not None and coach_offset is not None:
        hours = round((coach_offset - system_offset).total_seconds() / 3600)
    rollover = cfg.get("day_rollover", "05:00")
    if abs(hours) >= 2:
        rep.warn(
            f"твоя таймзона в настройках — {tz}, а часы этой машины идут на {abs(hours)} часов "
            f"{'вперёд' if hours < 0 else 'назад'}. Если это не так, поправь config.json: "
            f"из-за расхождения день может записаться не в ту дату"
        )
    else:
        rep.ok(f"таймзона {tz}, сутки переключаются в {rollover}")
    return cfg


def check_working_files(pack: Path, me: Path, rep: Report):
    """Шаблон живёт в фундаменте, рабочая копия — в личном. Считаем недостающими только те,
    у которых шаблон реально есть: пак может ехать урезанным, и врать про это не надо."""
    missing = [
        f"me/{dest}"
        for template, dest in coachlib.WORKING_FILES
        if (pack / template).exists() and not (me / dest).exists()
    ]
    if missing:
        rep.fail("нет рабочих файлов: " + ", ".join(missing) + " — запусти установщик: bash scripts/install.sh")
    elif any((pack / template).exists() for template, _ in coachlib.WORKING_FILES):
        rep.ok("рабочие файлы на месте")


def check_legacy_layout(pack: Path, me: Path, rep: Report):
    """Инстанс, поставленный до разделения корней, держит личное в корне пака.

    Это ❌, а не предупреждение: скрипты уже читают me/, и пока перенос не сделан, коуч
    работает с пустой историей — стрик ноль, профиль шаблонный. Человек в этот момент
    решает, что потерял записи. Говорим прямо и даём ровно ту команду, которая лечит.
    """
    if me.resolve() == pack.resolve():
        return
    stale = coachlib.legacy_personal(pack)
    if stale:
        rep.fail(
            "старая раскладка: твои записи в корне пака (" + ", ".join(stale[:3])
            + (f" и ещё {len(stale) - 3}" if len(stale) > 3 else "")
            + "), а коуч читает me/ — пока не перенесены, он тебя не помнит. "
            + "Посмотреть и перенести: python3 tools/migrate_legacy.py [--apply]"
        )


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


def check_privacy(pack: Path, me: Path, rep: Report):
    """Проверяем ФАКТ закрытия каждого личного пути, а не наличие подстрок в .gitignore.

    Подстрока «tracking/daily» может стоять в комментарии, а дневник при этом уезжать в git.
    Спрашиваем у самого git: закрыт путь или нет.

    Спрашиваем про пути ВНУТРИ `me/` — после разделения корней личное лежит только там,
    и закрытым обязан быть весь каталог, а не перечисленные когда-то файлы.
    """
    path = pack / ".gitignore"
    if not path.exists():
        rep.fail("нет .gitignore коуча — твои записи могут уехать в git. Верни его: bash scripts/install.sh")
        return

    import subprocess

    year = coachlib.now().year
    personal = [
        f"tracking/metrics-{year}.jsonl",
        "tracking/daily/2026-08/12.md",
        "tracking/daily/2026-08-12.md",
        "tracking/body-log.md",
        "personal/core/profile.md",
        "personal/core/people.md",
        "personal/patterns/procrastination.md",
        "personal/diary/2026-08-12.md",
        "business/goals.md",
        "business/open-loops.md",
        "business/decisions.md",
        "business/commitments.md",
        "business/projects-notes/x.md",
        "inbox/transcripts/planerka.md",
        "data/life.db",
        "state.md",
        "config.json",
        "overrides.md",
        "weekly/2026-W33.md",
        "monthly/2026-08.md",
    ]
    # Спрашиваем git из каталога личного: он может лежать и вне пака (COACH_ME).
    # Если каталога ещё нет — проверять НЕЧЕГО, и говорить «закрыто» в этом случае нельзя:
    # зелёная строка про непроверенное — худший вид вранья в этом скрипте.
    if not me.exists():
        rep.warn("личного каталога ещё нет — проверять было нечего, скажу после первой записи")
        return

    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=me, capture_output=True, text=True, timeout=10,
        )
        if inside.returncode != 0:
            # Каталог вне git — уехать сейчас некуда. Но правило проверить всё равно надо:
            # человек однажды заведёт тут репозиторий, и защита должна быть готова заранее.
            check_privacy_by_text(path, rep, extra="записи пока вне git — уехать некуда")
            return

        # `.gitignore` не действует на файл, который УЖЕ в индексе. «Закрыт правилом» и
        # «не уедет» — разные вещи, и путать их нельзя: именно так личное и уезжает.
        tracked = subprocess.run(["git", "ls-files", "--", "."],
                                 cwd=me, capture_output=True, text=True, timeout=10)
        already = [line for line in tracked.stdout.splitlines() if line.strip()]
        if already:
            rep.fail(
                "эти записи УЖЕ в git, правило их не спасёт: " + ", ".join(already[:4])
                + (f" и ещё {len(already) - 4}" if len(already) > 4 else "")
                + " — убрать из индекса: git rm --cached -r <путь>. "
                + "Если уже пушил — они в истории удалённого репозитория, чистить надо её"
            )
            return

        leaking = []
        for rel in personal:
            res = subprocess.run(["git", "check-ignore", "-q", rel],
                                 cwd=me, capture_output=True, timeout=10)
            if res.returncode != 0:
                leaking.append("me/" + rel)
        if leaking:
            rep.fail(
                "git НЕ закрывает твои записи: " + ", ".join(leaking[:4])
                + (" и ещё " + str(len(leaking) - 4) if len(leaking) > 4 else "")
                + " — верни защиту: bash scripts/install.sh"
            )
        else:
            rep.ok("проверил у git: твои записи закрыты, наружу не уедут")
    except (OSError, subprocess.SubprocessError):
        check_privacy_by_text(path, rep, extra="git недоступен")


def check_privacy_by_text(path: Path, rep: Report, extra: str):
    """Запасная проверка, когда спросить git нельзя: смотрим сами правила, а не комментарии."""
    rules = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    missing = []
    # Правило ровно на каталог личного. Раньше проверка смотрела «кончается на me» — и
    # принимала за защиту `readme`, `some/theme` и даже `!me/`, то есть отмену игнора.
    if not any(rule.rstrip("/") == "me" and not rule.startswith("!") for rule in rules):
        missing.append("каталог me/ целиком")
    if missing:
        rep.fail(f".gitignore не закрывает: {', '.join(missing)} — записи могут уехать в git ({extra})")
    else:
        rep.warn(f"проверил только текст .gitignore, он выглядит целым ({extra})")


def check_rhythm(store: coachlib.Store, today, rep: Report):
    yesterday = today - timedelta(days=1)
    streak = coachlib.streak(store.rows, today)
    best = coachlib.best_streak(store.rows)
    if not store.rows:
        rep.ok("истории пока нет — начнём с первого вечернего чека")
        return
    if coachlib.is_closed(store.get(today)):
        rep.ok(f"сегодня ({today.isoformat()}) закрыт")
    elif coachlib.is_closed(store.get(yesterday)):
        # Строка за сегодня может уже быть (утро записало сон) — но день от этого не закрыт.
        rep.ok(f"вчера ({yesterday.isoformat()}) закрыт, сегодняшний вечер ещё впереди")
    else:
        rep.warn(f"вечер за {yesterday.isoformat()} не закрыт — скажи «вечерний чек», доберём")
    rep.ok(f"стрик {streak}, лучший {best}")


def hook_line(store: coachlib.Store, today, hour: int, legacy: list = ()) -> str:
    """Одна строка на входе в сессию. Молчим, пока говорить не о чем.

    Говорим ровно в двух случаях: вчерашний вечер остался незакрытым, либо уже вечер, а
    сегодняшний день не закрыт. Запись сна за сегодня закрытием НЕ считается.

    Исключение — старая раскладка. Раньше проверка «нет записей → молчим» глушила хук
    ровно тогда, когда история человека лежала не там: он узнавал о беде, только заметив
    стрик 1 вместо сорока.
    """
    if legacy:
        return "[коуч] твои записи в старой раскладке — перенос: python3 tools/migrate_legacy.py"
    if not store.rows or coachlib.is_closed(store.get(today)):
        return ""
    streak = coachlib.streak(store.rows, today)
    yesterday = today - timedelta(days=1)
    if not coachlib.is_closed(store.get(yesterday)):
        return f"[коуч] вечер за {yesterday.isoformat()} не закрыт · стрик {streak}"
    if hour >= 19:
        return f"[коуч] сегодняшний вечер ещё не закрыт · стрик {streak}"
    return ""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Самопроверка коуча.")
    p.add_argument("--fix", action="store_true", help="починить дубли и битые строки")
    p.add_argument("--hook", action="store_true", help="одна строка для приветствия сессии")
    args = p.parse_args(argv)

    pack = coachlib.pack_root()
    me = coachlib.me_root()
    cfg = coachlib.load_config(me) if (me / "config.json").exists() else {"tz": None, "day_rollover": "05:00"}
    moment = coachlib.now(cfg)
    today = coachlib.logical_date(moment, coachlib.rollover_hour(cfg))
    store = coachlib.Store(me)

    if args.hook:
        line = hook_line(store, today, moment.hour,
                         legacy=coachlib.legacy_personal(pack) if me != pack else [])
        if line:
            print(line)
        return 0

    rep = Report()
    # Куда именно смотрел — первой строкой. Без этого прогон из копии, у которой в шелле
    # висит чужой COACH_ROOT, выглядит в отчёте неотличимо от прогона по своей папке.
    rep.ok(f"фундамент: {pack}")
    rep.ok(f"личное: {me}")
    if os.environ.get("COACH_NOW"):
        rep.warn(f"время взято из COACH_NOW={os.environ['COACH_NOW']} — "
                 "все дни считаются от него, дни склеятся")
    version = sys.version_info
    if version < (3, 9):
        rep.fail(f"нужен Python 3.9+, у тебя {version.major}.{version.minor}")
    else:
        rep.ok(f"Python {version.major}.{version.minor}")

    check_config(me, rep)
    check_working_files(pack, me, rep)
    check_legacy_layout(pack, me, rep)

    if args.fix and (store.broken or store.duplicates_merged):
        check_metrics(me, store, rep, fix=True)
        store.save()
    else:
        check_metrics(me, store, rep, fix=False)

    check_permissions(pack, rep)
    check_privacy(pack, me, rep)
    check_rhythm(store, today, rep)
    rep.show()
    return 1 if rep.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
