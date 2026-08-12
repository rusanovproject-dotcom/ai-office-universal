#!/usr/bin/env python3
"""Отчёт дня: стрик, недельные столбики, тело отчёта из слов человека.

Числа считает ТОЛЬКО этот скрипт — коуч их цитирует, а не пересчитывает своей головой
(иначе стрик разъезжается на первой же заморозке). Слова человека скрипт не сочиняет:
он вставляет их дословно из --texts.

Примеры:
  python3 tools/report.py                       # отчёт за логический сегодня
  python3 tools/report.py --date 2026-08-11 --mode short
  python3 tools/report.py --streak              # только число, для цитирования
  echo '{"good":"дожал презентацию"}' | python3 tools/report.py --texts -
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coachlib  # noqa: E402

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

TEXT_LABELS = [
    ("good", "зашло"),
    ("gap", "не хватило"),
    ("blocker", "затык"),
    ("tomorrow", "завтра"),
]


def coach_root() -> Path:
    import os

    override = os.environ.get("COACH_ROOT")
    return Path(override) if override else Path(__file__).resolve().parents[1]


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def human_date(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]}"


def pick_mode(row: dict | None, requested: str) -> str:
    if requested != "auto":
        return requested
    if not row:
        return "full"
    if row.get("day_type") == "freeze":
        return "freeze"
    if row.get("check_done") in ("min", "none"):
        return "short"
    return "full"


def charge_text(row: dict | None):
    if not row:
        return None
    value, estimate = coachlib.charge(row)
    if value is None:
        return None
    return f"~{round(value * 10)}%" + (" (прикидка)" if estimate else "")


def render(day: date, row, mode, streak, best, week, texts, blocker_repeat: int = 0) -> str:
    head = f"🗓 {human_date(day)}"
    short_head = head + (f" · ★ {texts['focus_week']}" if texts.get("focus_week") else "")

    streak_line = f"стрик {streak} {plural(streak, 'день', 'дня', 'дней')}"
    if mode == "freeze":
        streak_line += " (сохранён)"
    if best and best > streak:
        streak_line += f" · лучший {best}"

    if mode == "freeze":
        return "\n".join([f"{short_head} · заморозка, день не пишем", streak_line])

    day_bits = []
    if row and row.get("day_score") is not None:
        day_bits.append(f"{row['day_score']}/10")
    charge = charge_text(row)
    if charge:
        day_bits.append(f"заряд {charge}")
    if row and row.get("tasks_planned") is not None:
        day_bits.append(f"задачи {row.get('tasks_done', 0)}/{row['tasks_planned']}")
    day_line = " · ".join(day_bits)

    if mode == "short":
        lines = [short_head + (f" · {day_line}" if day_line else ""), streak_line]
        return "\n".join(lines)

    week_line = f"неделя пн→вс │{week['line']}│"
    if week["average"] is not None:
        week_line += f" среднее {week['average']:g} за {week['coverage']} {plural(week['coverage'], 'день', 'дня', 'дней')}"
        if week["delta"] is not None:
            sign = "+" if week["delta"] >= 0 else "−"
            week_line += f" · {sign}{abs(week['delta']):g} к прошлой"
    elif week["coverage"] == 1:
        week_line += " первый день недели"

    lines = [head, ""]
    if day_line:
        lines.append(f"Оценка дня: {day_line}")
    if texts.get("focus_week"):
        lines.append(f"🎯 Недельный фокус: {texts['focus_week']}")
    lines.append(f"📊 {week_line}")
    lines.append(f"🔥 {streak_line}")

    done = [texts[key] for key in ("facts", "good") if texts.get(key)]
    blocker = texts.get("blocker") or (row or {}).get("blocker")
    blocker_line = blocker or "пока не назван"
    if blocker and blocker_repeat >= 3:
        blocker_line += f" ({blocker_repeat}-й день подряд)"

    blocks = [
        ("✅ Что сделано, за что благодарен себе:", "\n".join(done)),
        ("❗ Чего не хватило до 10ки:", texts.get("gap", "")),
        ("🔒 ГЛАВНЫЙ ЗАТЫК ДНЯ:", blocker_line),
        ("➡️ Что одно завтра сделаю лучше:", texts.get("tomorrow", "")),
    ]
    for title, value in blocks:
        if not value and title.startswith(("✅", "❗", "➡️")):
            continue  # пустое не показываем: пустая подпись выглядит как недоделка
        lines.append("")
        lines.append(title)
        lines.append(value)
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Собрать отчёт дня: числа считает скрипт, слова берёт от человека.")
    p.add_argument("--date", help="дата отчёта ГГГГ-ММ-ДД (по умолчанию — логический сегодня)")
    p.add_argument("--mode", choices=("auto", "full", "short", "freeze"), default="auto")
    p.add_argument("--texts", metavar="ФАЙЛ|-", help="JSON со словами человека: focus_week, facts, good, gap, blocker, tomorrow")
    p.add_argument("--field", default="day_score", help="какое поле рисуем столбиками")
    p.add_argument("--streak", action="store_true", help="напечатать только число стрика")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    root = coach_root()
    cfg = coachlib.load_config(root)
    moment = coachlib.now(cfg)
    today = coachlib.logical_date(moment, coachlib.rollover_hour(cfg))
    day = date.fromisoformat(args.date) if args.date else today

    store = coachlib.Store(root)
    rows = store.rows
    streak = coachlib.streak(rows, today)

    if args.streak:
        print(streak)
        return 0

    texts = {}
    if args.texts:
        raw = sys.stdin.read() if args.texts == "-" else Path(args.texts).read_text(encoding="utf-8")
        raw = raw.strip()
        if raw:
            try:
                texts = json.loads(raw)
            except json.JSONDecodeError as exc:
                print(f"не разобрал --texts: {exc}", file=sys.stderr)
                return 2

    row = store.get(day)
    if row is None:
        # Предупреждение коучу, не человеку: отчёт без цифр дня — это тихий провал такта.
        print(
            f"внимание: записи за {day.isoformat()} нет — сначала запиши чек "
            f"(python3 tools/checkin.py …), потом собирай отчёт",
            file=sys.stderr,
        )
    mode = pick_mode(row, args.mode)
    best = coachlib.best_streak(rows)
    week = coachlib.week_bars(rows, day, field=args.field)
    blocker_missing = not (texts.get("blocker") or (row or {}).get("blocker"))
    repeat = coachlib.blocker_repeat(rows, day)

    if args.json:
        print(
            json.dumps(
                {
                    "date": day.isoformat(),
                    "weekday": WEEKDAYS[day.weekday()],
                    "mode": mode,
                    "row": row,
                    "streak": streak,
                    "best": best,
                    "blocker_missing": blocker_missing,
                    "blocker_repeat": repeat,
                    "row_missing": row is None,
                    "week": {
                        "cells": week["cells"],
                        "line": week["line"],
                        "values": week["values"],
                        "coverage": week["coverage"],
                        "average": week["average"],
                        "previous_average": week["previous_average"],
                        "delta": week["delta"],
                    },
                    "texts": texts,
                    "report": render(day, row, mode, streak, best, week, texts, repeat),
                },
                ensure_ascii=False,
            )
        )
        return 0

    print(render(day, row, mode, streak, best, week, texts, repeat))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
