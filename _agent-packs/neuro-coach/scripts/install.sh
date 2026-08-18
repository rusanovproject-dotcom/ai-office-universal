#!/usr/bin/env bash
# Установка коуча: рабочие файлы, конфиг, разрешения, защита записей, самопроверка.
#
# Запускается одной командой из папки коуча:  bash scripts/install.sh
# Повторный запуск безопасен: существующие файлы и данные НЕ трогает.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
# Ставим в ТУ папку, из которой запущены. Унаследованный из шелла COACH_ROOT уводил
# bootstrap и doctor в чужой инстанс: пробная установка молча писала в боевой, а отчёт
# описывал не ту папку — по выводу это было неотличимо.
export COACH_ROOT="$ROOT"
ME_ROOT="$(python3 -c 'import sys; sys.path.insert(0, "tools"); import coachlib; print(coachlib.me_root())')"

say() { printf '%s\n' "$1"; }

say "Ставлю коуча в: $ROOT"
say "Личное будет в:  $ME_ROOT"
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

# ---------------------------------------------------------------- 2. Защита записей
# Идёт ДО разворачивания личного дерева: правило дешевле данных. Раньше между созданием
# me/ и созданием .gitignore висел блокирующий вопрос про часовой пояс — Ctrl-C на нём
# оставлял личное на диске вообще без правил.
# Эталон правил лежит рядом (scripts/gitignore.template) — его не сносит обновление офиса,
# в отличие от самого .gitignore. Существующий файл НЕ затираем: дописываем недостающее,
# чужие правила человека остаются на месте.
if [ ! -f scripts/gitignore.template ]; then
  say "! не нашёл scripts/gitignore.template — защиту записей проверь сам: python3 tools/doctor.py"
elif [ ! -f .gitignore ]; then
  cp scripts/gitignore.template .gitignore
  say "· .gitignore создан — твои записи остаются на твоём диске"
else
  added=0
  while IFS= read -r rule; do
    case "$rule" in ""|\#*) continue ;; esac
    if ! grep -qxF "$rule" .gitignore; then
      [ "$added" -eq 0 ] && printf '\n# --- восстановлено установщиком коуча ---\n' >> .gitignore
      printf '%s\n' "$rule" >> .gitignore
      added=$((added + 1))
    fi
  done < scripts/gitignore.template
  if [ "$added" -gt 0 ]; then
    say "· дописал в .gitignore недостающих правил: $added (твои строки не тронул)"
  else
    say "· .gitignore на месте — твои записи не уедут в git"
  fi
fi

# ---------------------------------------------------------------- 3. Рабочие файлы
bash scripts/bootstrap.sh | sed 's/^/· /'

# ---------------------------------------------------------------- 4. Конфиг (таймзона + откат суток)
# Конфиг — личный файл (таймзона человека, его чат, его расписание), поэтому живёт в me/.
CONFIG="$ME_ROOT/config.json"
if [ -f "$CONFIG" ]; then
  say "· $CONFIG уже есть — не трогаю"
else
  # Таймзону машины брать нельзя вслепую: офис часто живёт на сервере, а сервер стоит в UTC.
  # Порядок: явное указание (COACH_TZ) → вопрос человеку, если есть терминал → догадка с пометкой.
  TZ_GUESS=""
  if [ -L /etc/localtime ]; then
    TZ_GUESS="$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')"
  elif [ -f /etc/timezone ]; then
    TZ_GUESS="$(cat /etc/timezone)"
  fi
  [ -n "$TZ_GUESS" ] || TZ_GUESS="Europe/Moscow"

  TZ_NAME="${COACH_TZ:-}"
  if [ -z "$TZ_NAME" ] && [ -t 0 ]; then
    say ""
    say "  Один вопрос. В какой ты часовой зоне? Это нужно, чтобы вечерний чек попадал в нужный день."
    say "  Похоже на: $TZ_GUESS   (Enter — согласиться, или впиши свою, например Asia/Novosibirsk)"
    printf '  > '
    read -r TZ_ANSWER || TZ_ANSWER=""
    TZ_NAME="${TZ_ANSWER:-$TZ_GUESS}"
  fi
  [ -n "$TZ_NAME" ] || TZ_NAME="$TZ_GUESS"

  # chat_id пустой: его вписывает движок бота при первом контакте, руками угадывать нечего.
  # Расписание — заготовка ритуалов; проактив включает движок, пак сам никуда не стучится.
  mkdir -p "$(dirname "$CONFIG")"
  cat > "$CONFIG" <<JSON
{
  "tz": "$TZ_NAME",
  "day_rollover": "05:00",
  "chat_id": null,
  "schedule": {
    "morning": "08:30",
    "evening": "21:30",
    "checkin_every_h": 3,
    "quiet_hours": ["23:00", "09:00"]
  },
  "heartbeat": false
}
JSON
  say "· таймзона: $TZ_NAME, сутки переключаются в 05:00"
  say "  (работаешь за полночь — чек в час ночи запишется во вчерашний день, так и задумано)"
  if [ -z "${COACH_TZ:-}" ] && [ ! -t 0 ]; then
    say "  ⚠️  зону взял с этой машины. Если офис на сервере, а живёшь ты в другом поясе —"
    say "      скажи коучу свою зону, он поправит config.json одной строкой"
  fi
fi

# ---------------------------------------------------------------- 5. Разрешения Claude Code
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
