#!/usr/bin/env python3
"""«Верни как было» — откат метрик к сохранённому снимку.

Коуч делает снимок каждый раз перед тем, как переписать файл дня. Если что-то пошло не так
(сбой, правка руками, неудачная починка), человек не должен разбираться в файлах: он говорит
«верни как было вчера», а коуч зовёт этот скрипт.

  python3 tools/restore.py              # показать снимки: номер, когда сделан, сколько дней внутри
  python3 tools/restore.py --apply 1    # вернуть снимок №1 (самый свежий)

Версия, которая была ДО восстановления, не выбрасывается: она сохраняется отдельным файлом,
чтобы откат никогда не был односторонней дверью.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coachlib  # noqa: E402




def describe(path: Path) -> str:
    rows, broken = 0, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            rows += 1 if isinstance(row, dict) and row.get("date") else 0
        except json.JSONDecodeError:
            broken += 1
    stamp = path.name.split(".bak.")[-1]
    human = stamp[:8] + " " + stamp[9:11] + ":" + stamp[11:13] if len(stamp) >= 13 else stamp
    tail = f", не разобрано строк: {broken}" if broken else ""
    return f"{human} · дней внутри: {rows}{tail}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Вернуть метрики к сохранённому снимку.")
    p.add_argument("--apply", type=int, metavar="НОМЕР", help="вернуть снимок с этим номером")
    p.add_argument("--year", type=int, help="год файла метрик (по умолчанию текущий логический)")
    args = p.parse_args(argv)

    root = coachlib.me_root()
    cfg = coachlib.load_config(root)
    today = coachlib.logical_date(coachlib.now(cfg), coachlib.rollover_hour(cfg))
    year = args.year or today.year
    tracking = root / "tracking"
    name = f"metrics-{year}.jsonl"
    current = tracking / name

    snaps = coachlib.snapshots(tracking, name)
    if not snaps:
        # Молчаливое «снимков нет» на старой раскладке толкает человека откатиться на
        # пустоту: его настоящие снимки лежат в корне пака, а смотрим мы в me/.
        pack = coachlib.pack_root()
        if root.resolve() != pack.resolve() and coachlib.snapshots(pack / "tracking", name):
            print("тут снимков нет, но они есть в старой раскладке — в корне пака.")
            print("сначала перенос: python3 tools/migrate_legacy.py --apply")
            return 0
        print("снимков пока нет — они появляются с первым изменением файла дня")
        return 0

    if args.apply is None:
        print("что могу вернуть:")
        for i, snap in enumerate(snaps, 1):
            print(f"  {i}. {describe(snap)}")
        if current.exists():
            print(f"\nсейчас в файле: {describe(current).split('· ')[-1]}")
        print("\nвернуть: python3 tools/restore.py --apply 1")
        return 0

    if not (1 <= args.apply <= len(snaps)):
        print(f"нет снимка с номером {args.apply}: их всего {len(snaps)}", file=sys.stderr)
        return 2

    chosen = snaps[args.apply - 1]
    if current.exists():
        rescued = coachlib.snapshot(current, tracking, tag="before-restore")
        print(f"текущую версию сохранил рядом: {rescued.name}")
    current.write_text(chosen.read_text(encoding="utf-8"), encoding="utf-8")
    store = coachlib.Store(root)
    print(f"вернул снимок от {describe(chosen)}")
    print(f"сейчас в истории дней: {len(store.rows)} · стрик {coachlib.streak(store.rows, today)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
