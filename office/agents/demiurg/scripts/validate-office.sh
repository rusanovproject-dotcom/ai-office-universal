#!/bin/bash
# Тонкая обёртка: канон живёт в office/scripts/validate-office.sh (единственный
# источник правды — две копии этого скрипта уже расходились, больше не дрейфуем).
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HERE"
while [ "$ROOT" != "/" ] && [ ! -f "$ROOT/office/scripts/validate-office.sh" ]; do ROOT="$(dirname "$ROOT")"; done
[ -f "$ROOT/office/scripts/validate-office.sh" ] || { echo "validate-office.sh: канон office/scripts/validate-office.sh не найден"; exit 1; }
exec bash "$ROOT/office/scripts/validate-office.sh" "$@"
