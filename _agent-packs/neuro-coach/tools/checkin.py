#!/usr/bin/env python3
"""Запись строки метрик за день. Одна дата — одна строка, всегда.

Гарантии, которые не должен держать в голове ни человек, ни модель:
  · логический день (сутки переключаются в 05:00 — чек в 01:30 идёт во вчерашнюю дату);
  · merge, а не replace (утро дописывает сон в ту же строку, вечер её не сносит);
  · починка дубля (две строки на дату сводятся в одну, а не превращаются в три).

Примеры:
  python3 tools/checkin.py --day-score 8 --energy 6 --stress 4 --focus 7 \
      --check-done full --tasks-planned 3 --tasks-done 2 --blocker "залипал в телефоне"
  python3 tools/checkin.py --date 2026-08-11 --sleep-h 7 --bedtime 01:00 --wake 08:00
  python3 tools/checkin.py --freeze
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coachlib  # noqa: E402
from coachlib import ValidationError  # noqa: E402


def coach_root() -> Path:
    import os

    override = os.environ.get("COACH_ROOT")
    return Path(override) if override else Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Записать строку метрик за день (upsert по дате).")
    p.add_argument("--date", help="дата строки ГГГГ-ММ-ДД (по умолчанию — логический сегодня)")
    p.add_argument("--day-score", type=int, help="удовлетворённость днём 1-10")
    p.add_argument("--check-done", choices=coachlib.CHECK_DONE_VALUES)
    p.add_argument("--tasks-planned", type=int)
    p.add_argument("--tasks-done", type=int)
    p.add_argument("--day-type", choices=coachlib.DAY_TYPE_VALUES)
    p.add_argument("--energy", type=int)
    p.add_argument("--stress", type=int)
    p.add_argument("--focus", type=int)
    p.add_argument("--blocker", help="затык дня — что КОНКРЕТНО останавливало (короткой фразой)")
    p.add_argument("--bedtime", help="во сколько лёг, ЧЧ:ММ")
    p.add_argument("--wake", help="во сколько встал, ЧЧ:ММ")
    p.add_argument("--sleep-h", type=float)
    p.add_argument("--workout", type=int, choices=(0, 1))
    p.add_argument("--anxiety", type=int)
    p.add_argument("--meaning", type=int)
    p.add_argument("--rested", type=int)
    p.add_argument("--freeze", action="store_true", help="заморозка: стрик сохраняется, день не пишем")
    p.add_argument("--rest", action="store_true", help="осознанный день отдыха: стрик +1")
    p.add_argument("--clear", action="append", default=[], metavar="ПОЛЕ", help="явно обнулить поле")
    p.add_argument("--json", action="store_true", help="машинный вывод")
    return p


FIELD_ARGS = (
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
)


def collect_fields(args) -> dict:
    fields = {}
    for name in FIELD_ARGS:
        value = getattr(args, name, None)
        if value is not None:
            fields[name] = value
    if args.freeze:
        fields["day_type"] = "freeze"
        fields.setdefault("check_done", "none")
    if args.rest:
        fields["day_type"] = "rest"
        fields.setdefault("check_done", "min")
    for name in args.clear:
        key = name.strip().replace("-", "_")
        if key not in coachlib.FIELD_ORDER:
            raise ValidationError(f"--clear {name}: такого поля в схеме нет")
        fields[key] = None
    return fields


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    root = coach_root()
    cfg = coachlib.load_config(root)
    moment = coachlib.now(cfg)
    today = coachlib.logical_date(moment, coachlib.rollover_hour(cfg))
    day = args.date or today.isoformat()

    try:
        fields = collect_fields(args)
        if not fields:
            raise ValidationError("нечего записывать: не передано ни одного поля")
        store = coachlib.Store(root)
        repaired = store.duplicates_merged
        row = store.upsert(day, fields)
        store.save()
    except ValidationError as exc:
        print(f"не записал: {exc}", file=sys.stderr)
        return 2

    streak = coachlib.streak(store.rows, today)
    value, estimate = coachlib.charge(row)
    charge_text = None if value is None else f"~{round(value * 10)}%" + (" (прикидка)" if estimate else "")

    if args.json:
        print(
            json.dumps(
                {
                    "date": day,
                    "row": row,
                    "streak": streak,
                    "best": coachlib.best_streak(store.rows),
                    "charge": value,
                    "charge_estimate": estimate,
                    "duplicates_repaired": repaired,
                },
                ensure_ascii=False,
            )
        )
    else:
        parts = [f"записано: {day}"]
        if row.get("check_done"):
            parts.append(f"чек {row['check_done']}")
        if row.get("day_type") in ("freeze", "rest"):
            parts.append(row["day_type"])
        if charge_text:
            parts.append(f"заряд {charge_text}")
        parts.append(f"стрик {streak}")
        print(" · ".join(parts))
        if repaired:
            print(f"починил дубль строк: {repaired}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
