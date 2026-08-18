#!/usr/bin/env python3
"""Перенос личных файлов из старой раскладки (корень пака) в дерево `me/`.

Для инстансов, поставленных до разделения корней. Без него обновление показало бы человеку
коуча, который его не помнит: метрики пустые, стрик ноль, профиль шаблонный.

Два закона:
  · **По умолчанию ничего не двигаем** — сначала показываем список, применяем по `--apply`.
    Перенос личных файлов не должен случаться сам собой внутри `git pull`.
  · **Ничего не затираем.** Файл уже есть в новом месте и отличается — оставляем оба и
    говорим об этом. Слить две версии может только человек.

Карта та же, что у установщика (`coachlib.WORKING_FILES`), плюс каталоги данных — один
список на весь пак, чтобы перенос и проверка не разъехались.

  python3 tools/migrate_legacy.py            # показать, что будет перенесено
  python3 tools/migrate_legacy.py --apply    # перенести
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coachlib  # noqa: E402

# Каталоги данных: «старый путь в корне пака → место в личном».
DIR_MOVES = (
    ("tracking/daily", "tracking/daily"),
    ("weekly", "weekly"),
    ("monthly", "monthly"),
    ("_archive", "_archive"),
)

# Шаблоны и заготовки — часть фундамента, они остаются на месте.
STAYS = {"TEMPLATE.md", ".gitkeep"}


def plan(pack: Path, me: Path) -> list:
    """Список (источник, приёмник) — то, что реально лежит на диске."""
    moves = []
    for template, dest in coachlib.WORKING_FILES:
        name = dest.split("/")[-1]
        prefix = ""
        if dest.startswith("personal/core/"):
            prefix = "core/"
        elif dest.startswith("personal/patterns/"):
            prefix = "patterns/"
        src = pack / (prefix + name)
        if src.is_file():
            moves.append((src, me / dest))

    if (pack / "config.json").is_file():
        moves.append((pack / "config.json", me / "config.json"))

    for path in sorted(pack.glob("tracking/metrics-[0-9][0-9][0-9][0-9].jsonl*")):
        moves.append((path, me / "tracking" / path.name))

    for old, new in DIR_MOVES:
        base = pack / old
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and path.name not in STAYS:
                moves.append((path, me / new / path.relative_to(base)))
    return moves


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Перенос личного из корня пака в me/.")
    p.add_argument("--apply", action="store_true", help="перенести (без него — только показать)")
    args = p.parse_args(argv)

    pack = coachlib.pack_root()
    me = coachlib.me_root()
    if me.resolve() == pack.resolve():
        print("личное и фундамент — один каталог, переносить нечего")
        return 0

    moves = plan(pack, me)
    if not moves:
        print("старой раскладки не нашёл — переносить нечего")
        return 0

    moved, conflicts = [], []
    for src, dest in moves:
        rel_src = src.relative_to(pack)
        rel_dest = dest.relative_to(me) if me in dest.parents or dest.is_relative_to(me) else dest
        if dest.exists():
            if filecmp.cmp(src, dest, shallow=False):
                if args.apply:
                    src.unlink()          # копия уже на месте, дубль в корне только путает
                continue
            conflicts.append((rel_src, rel_dest))
            continue
        if args.apply:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
        moved.append((rel_src, rel_dest))

    head = "Перенесено" if args.apply else "Будет перенесено (это сухой прогон)"
    print(f"{head}: {len(moved)}")
    for rel_src, rel_dest in moved:
        print(f"  {rel_src}  →  me/{rel_dest}")

    if conflicts:
        print("")
        print("НЕ ТРОНУЛ — в новом месте уже лежит другой файл, свести можешь только ты:")
        for rel_src, rel_dest in conflicts:
            print(f"  ! {rel_src}  ↔  me/{rel_dest}")

    if not args.apply:
        print("")
        print("Применить: python3 tools/migrate_legacy.py --apply")
    else:
        print("")
        print("Проверься: python3 tools/doctor.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
