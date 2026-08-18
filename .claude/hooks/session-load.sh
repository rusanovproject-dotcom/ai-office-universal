#!/bin/bash
# session-load.sh — ЕДИНСТВЕННЫЙ SessionStart-инжект офиса (не плодить вторые:
# хук-налог компаундится за ход). Чистый bash: файлы >лимита в контекст НЕ грузятся.
# Инжектит: профиль + шапку прогресса + память Директора + максимум 2 сигнала.
# Состояние каденсов: office/ops/.session-state (gitignored). Каденсы в СЕССИЯХ, не днях.

OFFICE_ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
cd "$OFFICE_ROOT" || exit 0

STATE_DIR="office/ops"
STATE="$STATE_DIR/.session-state"
mkdir -p "$STATE_DIR" 2>/dev/null

# --- state: key=value построчно ---
get_state() { grep -m1 "^$1=" "$STATE" 2>/dev/null | cut -d= -f2-; }
set_state() {
  local k="$1" v="$2" tmp="$STATE.tmp"
  { grep -v "^$k=" "$STATE" 2>/dev/null; echo "$k=$v"; } > "$tmp" && mv "$tmp" "$STATE"
}

counter=$(get_state counter); counter=$((${counter:-0} + 1)); set_state counter "$counter"

echo "=== [офис: контекст сессии] ==="

# ── 1. Профиль (или сигнал онбординга) ──────────────────────────────────────
# Маркер ищем с учётом markdown-bold: «**Онбординг:** пройден 2026-07-08».
# «не пройден» НЕ матчится (после «:» и пробелов должно идти сразу «пройден»).
PROFILE="office/client-profile.md"
onboarded=false
if [ -f "$PROFILE" ] && grep -qE 'Онбординг:\*{0,2}[[:space:]]*пройден' "$PROFILE" 2>/dev/null; then
  onboarded=true
  echo ""
  echo "[profile] office/client-profile.md:"
  sed -n '1,150p' "$PROFILE"
fi

# ── 2. Шапка прогресса программы ────────────────────────────────────────────
if [ -f "office/strategy/progress-index.md" ]; then
  echo ""
  echo "[progress] шапка office/strategy/progress-index.md:"
  sed -n '1,20p' "office/strategy/progress-index.md"
fi

# ── 3. Последние ~15 строк памяти Директора ─────────────────────────────────
DMEM="office/agents/director/memory.md"
if [ -f "$DMEM" ]; then
  echo ""
  echo "[memory] хвост памяти Директора:"
  tail -15 "$DMEM"
fi

# ── 4. Сбор СИГНАЛОВ (покажем максимум 2, приоритет + старение) ─────────────
# Порядок: онбординг > inbox > память-лимит > память-не-пополнялась > уборка.
# Старение: сигнал, отложенный ≥2 сессии подряд, получает приоритет над inbox —
# иначе вечно непустой inbox морит голодом сигналы памяти.
sig_keys=(); sig_texts=()
add_sig() { sig_keys+=("$1"); sig_texts+=("$2"); }

if ! $onboarded; then
  add_sig onboarding "Онбординг не пройден (профиль пуст). Предложи пользователю мягко: пара вопросов — и все помощники будут понимать контекст. Скажи \"давай начнём\" → /setup."
fi

# Служебное не считаем: prework.md — постоянный дом pre-work (не «неразобранное»),
# _examples/ — демо-контент шаблона, скрытые (.DS_Store и пр.) — мусор ОС.
inbox_n=$(find inbox -type f ! -name "README.md" ! -name ".gitkeep" ! -name "prework.md" ! -name ".*" ! -path "*/_examples/*" ! -path "*/.*/*" 2>/dev/null | wc -l | tr -d ' ')
if [ "${inbox_n:-0}" -gt 0 ]; then
  add_sig inbox "В inbox/ лежит файлов: $inbox_n. Скажи пользователю: «есть неразобранное — скажи \"разбери инбокс\"»."
fi

# Коуч: вечер вчера не закрыт. Это НЕ проактив коуча (в первой фазе он не стучится сам) —
# просто строка офиса при входе. Молчит, если коуча нет, день закрыт или истории ещё нет.
COACH_DOCTOR="office/agents/neuro-coach/tools/doctor.py"
if [ -f "$COACH_DOCTOR" ] && command -v python3 >/dev/null 2>&1; then
  coach_line=$(python3 "$COACH_DOCTOR" --hook 2>/dev/null)
  if [ -n "$coach_line" ]; then
    add_sig coach "$coach_line. Скажи пользователю ОДНОЙ строкой, без нажима: «вечер вчера остался незакрытым — коуч доберёт, если захочешь: открой папку office/agents/neuro-coach/ отдельной сессией и скажи \"вечерний чек\"». Не уговаривай и не повторяй дважды."
  fi
fi

over_limit=""
for m in office/agents/*/memory.md; do
  [ -f "$m" ] || continue
  ml=$(wc -l < "$m" | tr -d ' ')
  [ "$ml" -gt 200 ] && over_limit="$over_limit $(basename "$(dirname "$m")")($ml)"
done
if [ -n "$over_limit" ]; then
  add_sig memlimit "Память переросла лимит 200 строк:$over_limit. Попроси агента прибраться: дубли слить, устаревшее — в memory-archive.md."
fi

# «память не пополнялась» — раз в ~3 сессии, по mtime memory.md vs последняя проверка.
# Каденс-счётчики двигаются при ПОКАЗЕ сигнала (в цикле показа ниже), не при генерации —
# иначе вытесненный сигнал молча ждёт следующий полный каденс (2 периода вместо 2 сессий).
last_mem=$(get_state last_mem_session)
if [ $((counter - ${last_mem:-0})) -ge 3 ]; then
  last_check=$(get_state last_mem_check)
  case "$last_check" in
    [0-9][0-9][0-9][0-9]-*) : ;;   # валидная дата
    *) last_check="" ;;            # битое/пустое значение — не скармливаем find
  esac
  if [ -z "$last_check" ]; then
    # первая проверка — инициализируем точку отсчёта, сигнала нет
    set_state last_mem_check "$(date '+%Y-%m-%d %H:%M:%S')"
    set_state last_mem_session "$counter"
  else
    fresh=$(find office/agents/*/memory.md -newermt "$last_check" 2>/dev/null | wc -l | tr -d ' ')
    if [ "${fresh:-0}" -gt 0 ]; then
      # память пополнялась — проверка пройдена, счётчик двигаем
      set_state last_mem_check "$(date '+%Y-%m-%d %H:%M:%S')"
      set_state last_mem_session "$counter"
    else
      add_sig memstale "Память агентов не пополнялась уже несколько сессий. Если агенты работали — напомни правило «после задачи — 1-3 датированные строки в memory.md»; если просто болтали — игнорируй."
    fi
  fi
fi

last_clean=$(get_state last_cleanup_session)
if [ $((counter - ${last_clean:-0})) -ge 15 ]; then
  add_sig cleanup "Прошло ~15 сессий с уборки. Предложи: поставить Риту (/install-agent office-cleaner) или прогнать bash office/scripts/validate-office.sh ."
fi

# ── старение: deferred_<key> ≥2 → приоритет над inbox ───────────────────────
promoted_keys=(); promoted_texts=(); rest_keys=(); rest_texts=()
for i in "${!sig_keys[@]}"; do
  k="${sig_keys[$i]}"
  d=$(get_state "deferred_$k")
  if [ "${d:-0}" -ge 2 ] && [ "$k" != "onboarding" ] && [ "$k" != "inbox" ]; then
    promoted_keys+=("$k"); promoted_texts+=("${sig_texts[$i]}")
  else
    rest_keys+=("$k"); rest_texts+=("${sig_texts[$i]}")
  fi
done
final_keys=(); final_texts=()
for i in "${!rest_keys[@]}"; do
  if [ "${rest_keys[$i]}" = "onboarding" ]; then final_keys+=("${rest_keys[$i]}"); final_texts+=("${rest_texts[$i]}"); fi
done
for i in "${!promoted_keys[@]}"; do final_keys+=("${promoted_keys[$i]}"); final_texts+=("${promoted_texts[$i]}"); done
for i in "${!rest_keys[@]}"; do
  if [ "${rest_keys[$i]}" != "onboarding" ]; then final_keys+=("${rest_keys[$i]}"); final_texts+=("${rest_texts[$i]}"); fi
done

shown=0
if [ "${#final_keys[@]}" -gt 0 ]; then
  echo ""
  echo "[сигналы] (максимум 2 за сессию, остальное подождёт)"
fi
for i in "${!final_keys[@]}"; do
  k="${final_keys[$i]}"
  if [ "$shown" -lt 2 ]; then
    echo "- ${final_texts[$i]}"
    set_state "deferred_$k" 0
    shown=$((shown + 1))
    # каденс-счётчики двигаются ЗДЕСЬ — сигнал реально показан
    case "$k" in
      memstale)
        set_state last_mem_check "$(date '+%Y-%m-%d %H:%M:%S')"
        set_state last_mem_session "$counter" ;;
      cleanup)
        set_state last_cleanup_session "$counter" ;;
    esac
  else
    d=$(get_state "deferred_$k")
    set_state "deferred_$k" $((${d:-0} + 1))
  fi
done

# ── 5. Скан сырья для wiki (бывший knowledge-autoingest — влит сюда) ─────────
[ -x .claude/hooks/knowledge-autoingest.sh ] && bash .claude/hooks/knowledge-autoingest.sh

exit 0
