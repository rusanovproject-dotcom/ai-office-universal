#!/usr/bin/env bash
# Установка коуча: рабочие файлы, конфиг, разрешения, защита записей, самопроверка.
#
# Запускается одной командой из папки коуча:  bash scripts/install.sh
# Повторный запуск безопасен: существующие файлы и данные НЕ трогает.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

say() { printf '%s\n' "$1"; }

say "Ставлю коуча в: $ROOT"
say ""

# ---------------------------------------------------------------- 1. Python
if command -v python3 >/dev/null 2>&1; then
  PYV="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
  say "· Python $PYV — есть"
else
  say "! Не нашёл python3. Он нужен, чтобы коуч гарантированно записывал твои дни."
  say "  macOS: поставь Xcode Command Line Tools (xcode-select --install)."
  say "  Windows/Linux: поставь Python 3 с python.org и запусти установку заново."
  exit 1
fi

# ---------------------------------------------------------------- 2. Рабочие файлы
bash scripts/bootstrap.sh | sed 's/^/· /'

# ---------------------------------------------------------------- 3. Конфиг (таймзона + откат суток)
if [ -f config.json ]; then
  say "· config.json уже есть — не трогаю"
else
  TZ_NAME=""
  if [ -L /etc/localtime ]; then
    TZ_NAME="$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')"
  elif [ -f /etc/timezone ]; then
    TZ_NAME="$(cat /etc/timezone)"
  fi
  [ -n "$TZ_NAME" ] || TZ_NAME="Europe/Moscow"
  cat > config.json <<JSON
{
  "tz": "$TZ_NAME",
  "day_rollover": "05:00"
}
JSON
  say "· config.json создан: таймзона $TZ_NAME, сутки переключаются в 05:00"
  say "  (работаешь за полночь — чек в час ночи запишется во вчерашний день, так и задумано)"
fi

# ---------------------------------------------------------------- 4. Разрешения Claude Code
mkdir -p .claude
if [ -f .claude/settings.json ]; then
  say "· .claude/settings.json уже есть — не трогаю"
else
  cat > .claude/settings.json <<'JSON'
{
  "permissions": {
    "allow": [
      "Bash(python3 tools/checkin.py:*)",
      "Bash(python3 tools/report.py:*)",
      "Bash(python3 tools/doctor.py:*)",
      "Bash(bash scripts/install.sh:*)",
      "Bash(bash scripts/bootstrap.sh:*)"
    ],
    "deny": [
      "Read(./.env)",
      "Read(./.env.*)"
    ]
  },
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"$CLAUDE_PROJECT_DIR/tools/doctor.py\" --hook 2>/dev/null || true"
          }
        ]
      }
    ]
  }
}
JSON
  say "· .claude/settings.json создан — скрипты больше не спрашивают доступ каждый вечер"
fi

# ---------------------------------------------------------------- 5. Защита записей
if [ -f .gitignore ] && grep -q "metrics-20" .gitignore && grep -q "tracking/daily" .gitignore; then
  say "· .gitignore на месте — твои записи не уедут в git"
else
  if [ -f .gitignore ]; then
    cp .gitignore ".gitignore.bak.$(date +%Y%m%d%H%M%S)"
    say "· .gitignore был неполный — старый сохранён рядом с пометкой .bak"
  fi
  cat > .gitignore <<'IGNORE'
# Личные данные инстанса — НЕ коммитить в публичный репозиторий.
# В git живут только шаблоны (*.template.*, TEMPLATE.md) — это и есть пак.

# Реальные дневниковые записи по дням
tracking/daily/20*/
tracking/daily/*/

# Метрики инстанса — рабочий файл создаётся из metrics.template.jsonl при онбординге.
tracking/metrics-20*.jsonl
tracking/metrics-20*.jsonl.bak
tracking/metrics-20*.jsonl.broken
tracking/metrics-20*.jsonl.tmp

# Свёрнутое сырьё и архив
_archive/*
!_archive/.gitkeep

# Реальные недельные/месячные отчёты (TEMPLATE остаётся)
weekly/20*.md
monthly/20*.md

# Рабочие файлы инстанса — создаются из *.template при онбординге
core/profile.md
core/drives.md
core/history.md
core/people.md
core/what-works.md
goals.md
state.md
config.json

# Внутренние процессные доки
docs/plans/
docs/review/
docs/REVIEW-PLAN.md

# Системное
.DS_Store
*.log
__pycache__/
*.pyc
IGNORE
  say "· .gitignore восстановлен — твои записи остаются на твоём диске"
fi

# ---------------------------------------------------------------- 6. Самопроверка
say ""
say "Проверяю себя:"
if python3 tools/doctor.py; then
  say ""
  say "Готово. Коуч на месте."
  say ""
  say "Что дальше:"
  say "  · первый раз — напиши ему «давай знакомиться»;"
  say "  · каждый вечер — «вечерний чек» (или /evening);"
  say "  · что-то пошло не так — «проверься», он сам расскажет что чинить."
  say ""
  say "Честно про первую версию: коуч не стучится сам — он приходит, когда приходишь ты."
else
  say ""
  say "Установка прошла, но самопроверка нашла проблемы — они выше со значком ❌."
  say "Скажи коучу «проверься» или запусти: python3 tools/doctor.py --fix"
  exit 1
fi
