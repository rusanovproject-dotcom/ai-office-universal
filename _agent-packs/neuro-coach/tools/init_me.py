#!/usr/bin/env python3
"""Разворачивает дерево личного (`me/`) из шаблонов фундамента. Идемпотентно.

Закон этого скрипта: **существующий файл под `me/` не трогается никогда**. Ни перезаписи,
ни «подмерджим шапку», ни chmod. Обновление фундамента вызывает его на каждом прогоне —
и если он хоть раз перепишет чужую строку, человек перестанет обновляться навсегда
(принцип 7 конституции; инцидент /update-office).

Карта путей — `coachlib.WORKING_FILES` и `coachlib.ME_DIRS`, чтобы установщик и doctor
не разъехались молча.
"""

from __future__ import annotations

import shutil
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import coachlib  # noqa: E402


def copy_if_absent(src: Path, dest: Path) -> bool:
    """Кладёт шаблон, только если рабочего файла ещё нет. Возвращает: создали или нет."""
    if dest.exists() or not src.exists():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return True


def init(pack: Path, me: Path, year: int) -> list:
    created = []

    for rel in coachlib.ME_DIRS:
        (me / rel).mkdir(parents=True, exist_ok=True)

    for template, dest in coachlib.WORKING_FILES:
        if copy_if_absent(pack / template, me / dest):
            created.append(f"me/{dest}")

    metrics = me / "tracking" / f"metrics-{year}.jsonl"
    if copy_if_absent(pack / "tracking" / "metrics.template.jsonl", metrics):
        created.append(f"me/tracking/{metrics.name}")

    return created


def main(argv=None) -> int:
    pack = coachlib.pack_root()
    me = coachlib.me_root()
    created = init(pack, me, coachlib.now().year)
    for name in created:
        print(f"создан: {name}")
    print("Готово. Дерево me/ на месте, существующие файлы не тронуты.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
