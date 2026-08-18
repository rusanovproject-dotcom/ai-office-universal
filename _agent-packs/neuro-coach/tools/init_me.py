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


def copy_if_absent(src: Path, dest: Path, missing: list) -> bool:
    """Кладёт шаблон, только если рабочего файла ещё нет. Возвращает: создали или нет.

    Пропавший шаблон не проглатывается: урезанный пак разворачивается «успешно», а
    отсутствие целей и драйвов вскрывается в первой же сессии целеполагания.
    """
    if not src.exists():
        missing.append(src.name)
        return False
    if dest.exists():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return True


def init(pack: Path, me: Path, year: int) -> tuple:
    created, missing = [], []

    for rel in coachlib.ME_DIRS:
        (me / rel).mkdir(parents=True, exist_ok=True)

    for template, dest in coachlib.WORKING_FILES:
        if copy_if_absent(pack / template, me / dest, missing):
            created.append(f"me/{dest}")

    metrics = me / "tracking" / f"metrics-{year}.jsonl"
    if copy_if_absent(pack / "tracking" / "metrics.template.jsonl", metrics, missing):
        created.append(f"me/tracking/{metrics.name}")

    return created, missing


def main(argv=None) -> int:
    pack = coachlib.pack_root()
    me = coachlib.me_root()

    # Старая раскладка — стоп. Развернуть пустое дерево поверх живой истории значит
    # показать человеку коуча, который его не помнит: метрики пустые, стрик ноль,
    # профиль шаблонный. Двигать его файлы молча тоже нельзя (в личное установщик не
    # заходит), поэтому единственный честный ход — остановиться и назвать команду.
    if me.resolve() != pack.resolve():
        legacy = coachlib.legacy_personal(pack)
        if legacy and not (me / "tracking").exists():
            print("Твои записи лежат в старой раскладке — в корне пака:", file=sys.stderr)
            for name in legacy[:8]:
                print(f"  · {name}", file=sys.stderr)
            if len(legacy) > 8:
                print(f"  · и ещё {len(legacy) - 8}", file=sys.stderr)
            print("", file=sys.stderr)
            print("Разворачивать пустое дерево поверх них не буду — коуч перестал бы тебя", file=sys.stderr)
            print("помнить. Сначала перенос (посмотреть, потом применить):", file=sys.stderr)
            print("  python3 tools/migrate_legacy.py", file=sys.stderr)
            print("  python3 tools/migrate_legacy.py --apply", file=sys.stderr)
            return 1

    try:
        created, missing = init(pack, me, coachlib.now().year)
    except NotADirectoryError as exc:
        print(f"на месте каталога дерева лежит файл: {exc.filename or exc}", file=sys.stderr)
        print("убери или переименуй его и запусти установку заново", file=sys.stderr)
        return 1
    except PermissionError as exc:
        print(f"нет прав на запись: {exc.filename or exc}", file=sys.stderr)
        return 1

    for name in created:
        print(f"создан: {name}")
    if missing:
        print("! в паке нет шаблонов: " + ", ".join(sorted(set(missing))))
        print("  пак приехал урезанным — доставь его целиком, иначе части памяти не будет")
    print("Готово. Дерево me/ на месте, существующие файлы не тронуты.")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
