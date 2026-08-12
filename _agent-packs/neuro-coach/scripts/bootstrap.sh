#!/usr/bin/env bash
# Инициализация рабочих файлов инстанса из шаблонов.
# Идемпотентный: копирует каждый *.template.* → рабочий файл ТОЛЬКО если рабочего ещё нет.
# Существующие данные ученика не трогает. Вызывается онбордингом (first-session) и вручную.
set -euo pipefail
cd "$(dirname "$0")/.."

copy_if_absent() { [ -f "$2" ] || { cp "$1" "$2"; echo "создан: $2"; }; }

copy_if_absent core/profile.template.md        core/profile.md
copy_if_absent core/drives.template.md         core/drives.md
copy_if_absent core/history.template.md        core/history.md
copy_if_absent core/people.template.md         core/people.md
copy_if_absent core/what-works.template.md     core/what-works.md
copy_if_absent goals.template.md               goals.md
copy_if_absent state.template.md               state.md

# Накопительный слой: сюда коуч пишет тревоги, обещания, отпущенные цели и подтверждённые
# паттерны — то есть самое личное. В git живут только шаблоны, рабочие копии остаются на диске.
copy_if_absent open-loops.template.md          open-loops.md
copy_if_absent decisions.template.md           decisions.md
copy_if_absent commitments.template.md         commitments.md
copy_if_absent patterns/energy.template.md          patterns/energy.md
copy_if_absent patterns/productivity.template.md    patterns/productivity.md
copy_if_absent patterns/procrastination.template.md patterns/procrastination.md

copy_if_absent tracking/metrics.template.jsonl "tracking/metrics-$(date +%Y).jsonl"

echo "Готово. Рабочие файлы на месте, существующие не тронуты."
