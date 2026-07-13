#!/bin/bash
# prompt-inject.sh — ЕДИНСТВЕННЫЙ UserPromptSubmit-инжект офиса (второй не заводить).
# Инжектит: [now] реальное время + [focus] шапку дня + детект вызова агента по имени
# + детект проекта по ключевым словам. Мягкая деградация ОБЕИХ веток: нет файла /
# карта пуста → ветка молчит. Каждый блок ≤3 строк — это подсказка, не лекция.

OFFICE_ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
cd "$OFFICE_ROOT" || exit 0

# ── промпт пользователя из stdin (JSON) — python3, фолбэк: пусто ─────────────
PROMPT=""
if command -v python3 >/dev/null 2>&1; then
  PROMPT=$(python3 -c "import sys,json
try: print(json.load(sys.stdin).get('prompt',''))
except Exception: pass" 2>/dev/null)
fi

# ── [now] — реальное время (модель не угадывает «утро/ночь» по старому контексту)
echo "[now] $(date '+%Y-%m-%d %H:%M (%a)') — реальное текущее время, авторитетно."

# ── [focus] — шапка дня из office/ops/today.md ───────────────────────────────
TODAY="office/ops/today.md"
if [ -f "$TODAY" ]; then
  # без grep -i: case-fold кириллицы не работает в C/POSIX-локали (Git Bash/WSL)
  if grep -qE "^[Рр]ежим:[[:space:]]*[Тт]ишина" "$TODAY" 2>/dev/null; then
    : # режим тишины — [focus]-сигналы глушатся до конца дня
  else
    # комменты шаблона <!-- … --> не считаются содержимым
    mit=$(grep -m1 "^MIT:" "$TODAY" 2>/dev/null | sed 's/<!--.*-->//' | sed 's/[[:space:]]*$//')
    mit_value=$(printf '%s' "$mit" | sed 's/^MIT:[[:space:]]*//')
    if [ -n "$mit_value" ]; then
      plan=$(grep -m1 "^План:" "$TODAY" 2>/dev/null | sed 's/<!--.*-->//' | sed 's/[[:space:]]*$//')
      # MIT не тронут N часов — по mtime файла дня (отметки пишутся туда же)
      if command -v python3 >/dev/null 2>&1; then
        idle_h=$(python3 -c "import os,time;print(int((time.time()-os.path.getmtime('$TODAY'))//3600))" 2>/dev/null)
      else
        idle_h=0
      fi
      idle_note=""
      [ "${idle_h:-0}" -ge 3 ] && idle_note=" · MIT не тронут ~${idle_h}ч"
      echo "[focus] $mit ${plan:+· $plan}$idle_note"
    else
      echo "[focus] план дня не заведён — предложи собрать MIT разговором за 2 минуты (запишешь в office/ops/today.md)."
    fi
  fi
fi
# нет today.md → ветка молчит (контур дня появится — заговорит)

# ── детект агента по имени + проекта по keywords (python3: кириллица ломает
#    байтовые cut/tr в BSD-утилитах; нет python3 → детекты молчат, [now]/[focus] живут)
if [ -n "$PROMPT" ] && command -v python3 >/dev/null 2>&1; then
  PROMPT="$PROMPT" python3 - <<'PYEOF'
import os, re, datetime

prompt = os.environ.get('PROMPT', '')
lc = prompt.lower()
head = lc.strip()[:80]  # начало фразы — зона вызова по имени

# --- агент по имени из карты команды ---
try:
    cards = open('office/map-team.md', encoding='utf-8').read()
    for m in re.finditer(r'^- \*\*([^*(]+?)\s*(?:\(([^)]*)\))?\*\*[^\n]*(?:\n(?!- \*\*)[^\n]*)*', cards, re.M):
        block = m.group(0)
        names = [m.group(1).strip().lower()]
        if m.group(2):
            names += [a.strip().lower() for a in m.group(2).split(',')]

        def called(n):
            # Имя = ЦЕЛОЕ слово в начале фразы: «стратег, …» — да,
            # «стратегия…»/«дизайнерский…» — нет (русская морфология любит префиксы).
            for cand in (n, '@' + n):
                if head == cand:
                    return True
                if head.startswith(cand) and not head[len(cand)].isalpha():
                    return True
            return False

        hit = next((n for n in names if n and called(n)), None)
        if hit:
            f = re.search(r'office/agents/[a-z0-9_-]+/(?:core|CLAUDE)\.md', block)
            path = f.group(0) if f else 'его core.md'
            print(f'[агент] Это вызов агента «{m.group(1).strip()}» — прочитай {path} (+memory.md, grep failures.md) ПЕРЕД первым ответом от его лица.')
            ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
            # один ключ, перезапись (дисциплина set_state) — НЕ append: иначе файл
            # растёт без предела и get_state вернёт старейшую запись
            try:
                sp = 'office/ops/.session-state'
                try:
                    lines = [l for l in open(sp, encoding='utf-8').read().splitlines()
                             if l and not l.startswith('persona_active=')]
                except OSError:
                    lines = []
                lines.append(f'persona_active={hit} {ts}')
                open(sp, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
            except OSError:
                pass
            break
except OSError:
    pass

# --- проект по keywords (latent: молчит пока в карте <2 проектов с keywords) ---
try:
    rows = [r for r in open('office/map-projects.md', encoding='utf-8').read().splitlines()
            if r.startswith('- **') and 'keywords:' in r]
    if len(rows) >= 2:
        matches = []
        for r in rows:
            nm = re.match(r'- \*\*([^*]+)\*\*', r)
            kw_part = r.split('keywords:', 1)[1]
            kws = [k.strip().lower() for k in re.split(r'[,;]', kw_part) if len(k.strip()) >= 3]
            if nm and any(k in lc for k in kws):
                matches.append(nm.group(1).strip())
        matches = sorted(set(matches))
        if len(matches) == 1:
            print(f'[проект] Задача похожа на проект «{matches[0]}» — прочитай его дом (путь в office/map-projects.md) ПЕРЕД работой.')
        elif len(matches) >= 2:
            print(f'[проект] Задача матчит несколько проектов: {", ".join(matches)}. Спроси пользователя, про какой из них — не угадывай.')
except OSError:
    pass
PYEOF
fi

exit 0
