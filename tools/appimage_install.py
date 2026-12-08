import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


WRAPPER = r'''#!/bin/sh
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
unset PYTHONPATH PYTHONHOME
DATA="$ROOT/data"
SHELLS="$ROOT/shell"
TRIAL="$DATA/update-trial.txt"
LOCK="$DATA/launcher.lock"
APP_RE='^v?[0-9]+(\.[0-9]+)*(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$'
SHELL_RE='^[0-9a-f]{16}$'
NONCE_RE='^[0-9a-f]{32}$'
STEP_RE='^(same|next|python\.old(-[0-9]+)?)$'
IFACE_RE='^[1-9][0-9]{0,8}$'
TRIM='s/^[[:space:]]*//;s/[[:space:]]*$//'
BOM='\r\357\273\277'
HOP=0
ROLLED_BACK=
TRIAL_NONCE=
CONFIRM_CORE=0
STOPPED=0
EPID=

say() {
  mkdir -p "$DATA/logs" 2>/dev/null
  printf '%s %s\n' "$(date +%H:%M:%S)" "$*" >> "$DATA/logs/launcher.log" 2>/dev/null
}

matches() {
  printf '%s\n' "$2" | LC_ALL=C grep -Eq -- "$1"
}

now_ms() {
  echo $(( $(date +%s%N) / 1000000 ))
}

read_pointer() {
  head -n 1 "$1" 2>/dev/null | tr -d "$BOM" | sed "$TRIM"
}

write_pointer() {
  printf '%s\n' "$2" > "$1.tmp" && mv "$1.tmp" "$1"
}

lock_free() {
  [ -e "$LOCK" ] || return 0
  if command -v flock >/dev/null 2>&1; then
    ( flock -n 9 ) 9>>"$LOCK" 2>/dev/null
  elif [ -x "$ROOT/python/bin/python3" ]; then
    "$ROOT/python/bin/python3" -I -c 'import fcntl, sys; fcntl.flock(open(sys.argv[1], "a+"), fcntl.LOCK_EX | fcntl.LOCK_NB)' "$LOCK" 2>/dev/null
  else
    return 1
  fi
}

wait_lock_free() {
  waited=0
  while [ "$waited" -lt 12 ]; do
    lock_free && return 0
    sleep 0.25
    waited=$((waited + 1))
  done
  lock_free
}

new_nonce() {
  nonce=$(od -An -N16 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n')
  matches "$NONCE_RE" "$nonce" || nonce=$(printf '%016x%016x' "$(date +%s)" "$$")
  printf '%s\n' "$nonce"
}

jget() {
  sed -n "s/^$1=\(.*\)\$/\1/p" "$TRIAL" | tr -d '\r' | head -n 1
}

journal_check() {
  JERR=
  if [ ! -s "$TRIAL" ]; then JERR='it is empty'; return 1; fi
  if [ -n "$(tail -c 1 "$TRIAL" | tr -d '\n')" ]; then JERR='the last line has no newline'; return 1; fi
  bad=$(tr -d '\r' < "$TRIAL" | LC_ALL=C grep -Ev '^$|^[a-z][a-z0-9_]{0,31}=[A-Za-z0-9._+-]{0,64}$' | head -n 1)
  if [ -n "$bad" ]; then JERR='a line is not key=value'; return 1; fi
  dup=$(tr -d '\r' < "$TRIAL" | grep -v '^$' | cut -d= -f1 | sort | uniq -d | head -n 1)
  if [ -n "$dup" ]; then JERR="it repeats $dup"; return 1; fi
  for key in state from_app to_app from_shell to_shell python nonce from_ui; do
    if ! tr -d '\r' < "$TRIAL" | grep -q "^$key="; then JERR="no $key"; return 1; fi
  done
  J_STATE=$(jget state)
  J_FROM_APP=$(jget from_app)
  J_TO_APP=$(jget to_app)
  J_FROM_SHELL=$(jget from_shell)
  J_TO_SHELL=$(jget to_shell)
  J_PYTHON=$(jget python)
  J_NONCE=$(jget nonce)
  J_FROM_UI=$(jget from_ui)
  case "$J_STATE" in applying|applied) ;; *) JERR='bad state'; return 1 ;; esac
  matches "$APP_RE" "$J_FROM_APP" || { JERR='bad from_app'; return 1; }
  matches "$APP_RE" "$J_TO_APP" || { JERR='bad to_app'; return 1; }
  if [ -n "$J_FROM_SHELL" ]; then matches "$SHELL_RE" "$J_FROM_SHELL" || { JERR='bad from_shell'; return 1; }; fi
  if [ -n "$J_TO_SHELL" ]; then
    matches "$SHELL_RE" "$J_TO_SHELL" || { JERR='bad to_shell'; return 1; }
  elif [ -n "$J_FROM_SHELL" ]; then
    JERR='bad to_shell'; return 1
  fi
  matches "$STEP_RE" "$J_PYTHON" || { JERR='bad python'; return 1; }
  matches "$NONCE_RE" "$J_NONCE" || { JERR='bad nonce'; return 1; }
  case "$J_FROM_UI" in tk|electron) ;; *) JERR='bad from_ui'; return 1 ;; esac
  if tr -d '\r' < "$TRIAL" | grep -q '^stub=' && [ "$(jget stub)" != old ]; then JERR='bad stub'; return 1; fi
  return 0
}

failed_list() {
  { tr -d "$BOM" < "$SHELLS/failed.txt"; } 2>/dev/null | sed "$TRIM" | LC_ALL=C grep -E "$SHELL_RE"
}

add_failed() {
  known=$(failed_list)
  if printf '%s\n' "$known" | grep -qx "$1"; then return 0; fi
  { if [ -n "$known" ]; then printf '%s\n' "$known"; fi; printf '%s\n' "$1"; } > "$SHELLS/failed.txt.tmp" \
    && mv "$SHELLS/failed.txt.tmp" "$SHELLS/failed.txt" || return 1
  say "wrapper: shell $1 marked failed"
}

revert_journal() {
  problems=
  failed=none
  if [ "$J_STATE" = applied ]; then
    if [ -n "$J_TO_SHELL" ] && [ "$J_TO_SHELL" != "$J_FROM_SHELL" ]; then
      failed=$J_TO_SHELL
      add_failed "$J_TO_SHELL" || problems="$problems failed.txt;"
    fi
    if sed 's/^state=.*/state=applying/' "$TRIAL" > "$TRIAL.tmp" && mv "$TRIAL.tmp" "$TRIAL"; then
      say "wrapper: trial $J_NONCE state=applying"
    else
      problems="$problems journal;"
    fi
  fi
  if [ "$J_FROM_APP" = "$J_TO_APP" ]; then
    app=kept
  elif [ ! -f "$ROOT/app/$J_FROM_APP/launcher/start.pyw" ]; then
    app=missing
  elif write_pointer "$ROOT/app/current.txt" "$J_FROM_APP" && rm -f "$ROOT/app/previous.txt"; then
    app=restored
  else
    app=failed
    problems="$problems app;"
  fi
  if [ "$J_PYTHON" = same ]; then
    python=kept
  else
    python=unchanged
    if [ "$J_PYTHON" != next ] && [ -d "$ROOT/$J_PYTHON" ]; then
      python=restored
      if [ -e "$ROOT/python" ]; then
        parked="$ROOT/python.failed"
        rm -rf "$parked"
        if [ -e "$parked" ]; then parked="$ROOT/python.failed-$(date +%s%N)"; fi
        mv "$ROOT/python" "$parked" || python=failed
      fi
      if [ "$python" = restored ]; then mv "$ROOT/$J_PYTHON" "$ROOT/python" || python=failed; fi
      if [ "$python" = failed ]; then problems="$problems python;"; fi
    fi
    if [ -e "$ROOT/python.next" ]; then
      if rm -rf "$ROOT/python.next"; then
        if [ "$python" = unchanged ]; then python=dropped; fi
      else
        python=failed
        problems="$problems python.next;"
      fi
    fi
  fi
  if [ "$J_FROM_SHELL" = "$J_TO_SHELL" ]; then
    shell=kept
  else
    if [ -n "$J_FROM_SHELL" ]; then
      write_pointer "$SHELLS/current.txt" "$J_FROM_SHELL"
    else
      rm -f "$SHELLS/current.txt"
    fi
    if [ "$?" -eq 0 ] && rm -f "$SHELLS/previous.txt"; then
      shell=restored
    else
      shell=failed
      problems="$problems shell;"
    fi
  fi
  if [ -z "$problems" ] && ! rm -f "$TRIAL"; then problems="$problems journal;"; fi
  say "wrapper: rolled back reason=$1 app=$J_FROM_APP<-$J_TO_APP:$app python=$python shell=${J_FROM_SHELL:-none}<-${J_TO_SHELL:-none}:$shell failed=$failed"
  if [ -n "$problems" ]; then
    say "wrapper: rollback incomplete, journal kept for the next start:$problems"
  fi
  ROLLED_BACK=$J_TO_APP
  TRIAL_NONCE=
  VERSION=$(cat "$ROOT/app/current.txt") || exit 1
}

recover_journal() {
  [ -e "$TRIAL" ] || return 0
  if ! journal_check; then
    mv "$TRIAL" "$TRIAL.bad" 2>/dev/null
    say "wrapper: update-trial.txt is invalid ($JERR); set aside as update-trial.txt.bad"
    return 0
  fi
  if [ "$J_STATE" = applying ]; then
    if lock_free; then
      revert_journal applying
    else
      say "wrapper: revert skipped, lock held"
    fi
  elif lock_free; then
    TRIAL_NONCE=$J_NONCE
  fi
}

swap_runtime() {
  [ -d "$ROOT/python.next" ] || return 0
  if ! wait_lock_free; then
    say "wrapper: swap runtime skipped: lock held"
    return 0
  fi
  swap_trial=
  recorded=
  if [ -e "$TRIAL" ]; then
    if ! journal_check || [ "$J_STATE" != applied ]; then
      say "wrapper: swap runtime skipped: update-trial.txt is not applied"
      return 0
    fi
    swap_trial=$J_NONCE
    TRIAL_NONCE=$J_NONCE
    case "$J_PYTHON" in python.old*) if [ ! -e "$ROOT/$J_PYTHON" ]; then recorded=$J_PYTHON; fi ;; esac
  fi
  old=$recorded
  [ -n "$old" ] || old="python.old-$(date +%s%N)"
  moving=0
  if [ -d "$ROOT/python" ]; then
    moving=1
    if [ -n "$swap_trial" ] && [ "$J_PYTHON" = next ]; then
      if ! { sed "s/^python=.*/python=$old/" "$TRIAL" > "$TRIAL.tmp" && mv "$TRIAL.tmp" "$TRIAL"; }; then
        say "wrapper: swap runtime skipped: $old could not be recorded in update-trial.txt"
        return 0
      fi
    fi
    if ! mv "$ROOT/python" "$ROOT/$old"; then
      say "wrapper: swap runtime failed: python could not move"
      return 0
    fi
  else
    old=none
  fi
  if ! mv "$ROOT/python.next" "$ROOT/python"; then
    if [ "$moving" -eq 1 ]; then mv "$ROOT/$old" "$ROOT/python"; fi
    say "wrapper: swap runtime failed: python.next could not move"
    return 0
  fi
  say "wrapper: swap runtime done old=$old trial=${swap_trial:-none}"
}

commit_trial() {
  if journal_check && [ "$J_STATE" = applied ] && [ "$J_NONCE" = "$1" ]; then
    rm -f "$TRIAL"
    say "wrapper: trial $1 confirmed in $2 ms app=$J_TO_APP shell=${J_TO_SHELL:-none}"
  else
    say "wrapper: trial $1 not committed: the journal changed during the start"
  fi
}

confirm_core() {
  if ! journal_check || [ "$J_STATE" != applied ] || [ "$J_NONCE" != "$1" ]; then
    say "wrapper: trial $1 not confirmed by Tk: the journal changed during the start"
    return 0
  fi
  if [ "$J_FROM_APP" = "$J_TO_APP" ] && [ "$J_PYTHON" = same ]; then return 0; fi
  if [ -e "$ROOT/python.next" ]; then
    say "wrapper: trial $1 not confirmed by Tk: python.next is waiting"
    return 0
  fi
  kept="app=$J_FROM_APP->$J_TO_APP python=$J_PYTHON"
  if [ "$J_FROM_SHELL" = "$J_TO_SHELL" ]; then
    if rm -f "$TRIAL"; then
      say "wrapper: trial $1 confirmed by Tk, nothing pending $kept"
    else
      say "wrapper: trial $1 not confirmed by Tk: update-trial.txt could not be written"
    fi
    return 0
  fi
  if sed -e "s/^from_app=.*/from_app=$J_TO_APP/" -e 's/^python=.*/python=same/' "$TRIAL" > "$TRIAL.tmp" \
    && mv "$TRIAL.tmp" "$TRIAL"; then
    say "wrapper: trial $1 app confirmed by Tk, shell pending $kept shell=${J_FROM_SHELL:-none}->$J_TO_SHELL"
  else
    rm -f "$TRIAL.tmp"
    say "wrapper: trial $1 not confirmed by Tk: update-trial.txt could not be written"
  fi
}

health_read() {
  H_SHELL=
  H_STREAK=0
  [ -e "$SHELLS/health.json" ] || return 0
  text=$({ tr -d '\r\n' < "$SHELLS/health.json"; } 2>/dev/null)
  found=$(printf '%s' "$text" | sed -n 's/.*"shell"[[:space:]]*:[[:space:]]*"\([0-9a-f]\{16\}\)".*/\1/p')
  count=$(printf '%s' "$text" | sed -n 's/.*"streak"[[:space:]]*:[[:space:]]*\([0-9]\{1,9\}\)[^0-9].*/\1/p')
  if [ -n "$found" ] && [ -n "$count" ]; then
    H_SHELL=$found
    H_STREAK=$count
  else
    say "wrapper: health.json is invalid; the streak starts again"
  fi
}

health_update() {
  health_read
  if [ "$2" = yes ]; then
    if [ "$H_SHELL" = "$1" ]; then streak=$((H_STREAK + 1)); else streak=1; fi
  else
    streak=0
  fi
  if [ "$streak" -gt 3 ]; then streak=3; fi
  printf '{"shell": "%s", "streak": %s}\n' "$1" "$streak" > "$SHELLS/health.json.tmp" \
    && mv "$SHELLS/health.json.tmp" "$SHELLS/health.json" 2>/dev/null
  say "wrapper: shell $1 start confirmed=$2 streak=$streak/3"
}

electron_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --uninstall) shift ;;
      --from|--continue-update|--rolled-back|--play-window)
        [ "$#" -ge 2 ] || return 1
        case "$2" in ''|--*) return 1 ;; esac
        shift 2 ;;
      --from=*|--continue-update=*|--rolled-back=*|--play-window=*)
        case "${1#*=}" in ''|--*) return 1 ;; esac
        shift ;;
      *) return 1 ;;
    esac
  done
  return 0
}

read_ui() {
  SETTING=ask
  [ -e "$DATA/launcher-ui.json" ] || return 0
  text=$({ tr -d "$BOM\n" < "$DATA/launcher-ui.json"; } 2>/dev/null)
  value=$(printf '%s' "$text" | sed -n 's/^[[:space:]]*{.*"ui"[[:space:]]*:[[:space:]]*"\([^"]*\)".*}[[:space:]]*$/\1/p')
  case "$value" in
    auto|tk|ask) SETTING=$value ;;
    *) say "launcher: launcher-ui.json has no valid ui; using ask" ;;
  esac
}

pick() {
  CHOICE=$1
  REASON=$2
}

read_shell() {
  SHELL_ID=
  IFACE=
  found=$(read_pointer "$SHELLS/current.txt")
  if matches "$SHELL_RE" "$found"; then
    iface=$({ tr -d "$BOM" < "$SHELLS/$found/interface.txt"; } 2>/dev/null | sed "$TRIM")
    if [ "$(printf '%s\n' "$iface" | wc -l)" -eq 1 ] && matches "$IFACE_RE" "$iface"; then
      SHELL_ID=$found
      IFACE=$iface
    fi
  fi
}

select_ui() {
  SETTING=-
  read_shell
  for arg in "$@"; do
    if [ "$arg" = --tk ]; then pick tk flag_tk; return 0; fi
  done
  for arg in "$@"; do
    if [ "$arg" = --play ]; then pick tk play; return 0; fi
  done
  if ! electron_args "$@"; then pick tk argument; return 0; fi
  read_ui
  if [ "$SETTING" = tk ]; then pick tk setting_tk; return 0; fi
  if [ -z "$SHELL_ID" ]; then pick tk no_shell; return 0; fi
  accepts=
  if matches "$APP_RE" "$VERSION"; then
    accepts=$({ tr -d "$BOM" < "$ROOT/app/$VERSION/electron/shell-accepts.txt"; } 2>/dev/null | sed "$TRIM" | grep -v '^$')
  fi
  if [ -z "$accepts" ] || [ -n "$(printf '%s\n' "$accepts" | LC_ALL=C grep -Ev "$IFACE_RE" | head -n 1)" ]; then
    pick tk no_accepts; return 0
  fi
  if ! printf '%s\n' "$accepts" | grep -qx "$IFACE"; then pick tk interface; return 0; fi
  if failed_list | grep -qx "$SHELL_ID"; then pick tk failed; return 0; fi
  if ! command -v setsid >/dev/null 2>&1; then pick tk no_setsid; return 0; fi
  if [ "$SETTING" = ask ]; then pick ask setting_ask; return 0; fi
  pick electron selected
}

log_start() {
  if [ "$CHOICE" = tk ] && [ ! -e "$SHELLS/current.txt" ]; then return 0; fi
  say "launcher: start ui=$CHOICE reason=$REASON setting=$SETTING app=$VERSION shell=${SHELL_ID:-none} interface=${IFACE:-none}$1"
}

run_tk() {
  kept_python=python.old
  if [ -n "$TRIAL_NONCE" ] && journal_check && [ "$J_NONCE" = "$TRIAL_NONCE" ]; then
    case "$J_PYTHON" in python.old-*) kept_python=$J_PYTHON ;; esac
  fi
  started=$(date +%s%N)
  "$ROOT/python/bin/python3" -I "$ROOT/app/$VERSION/launcher/start.pyw" "$@"
  status=$?
  elapsed=$(( $(date +%s%N) - started ))
  if [ "$status" -ne 0 ] && [ "$elapsed" -le 6000000000 ]; then
    PREVIOUS=$(cat "$ROOT/app/previous.txt" 2>/dev/null)
    if [ -n "$PREVIOUS" ] && [ "$PREVIOUS" != "$VERSION" ] && [ -f "$ROOT/app/$PREVIOUS/launcher/start.pyw" ]; then
      mkdir -p "$ROOT/data/logs"
      printf "%s wrapper: %s exited %s; back to %s\n" "$(date +%H:%M:%S)" "$VERSION" "$status" "$PREVIOUS" >> "$ROOT/data/logs/launcher.log"
      if printf "%s\n" "$PREVIOUS" > "$ROOT/app/current.txt.tmp" && mv "$ROOT/app/current.txt.tmp" "$ROOT/app/current.txt"; then
        if [ -d "$ROOT/$kept_python" ]; then rm -rf "$ROOT/python.failed"; mv "$ROOT/python" "$ROOT/python.failed" && mv "$ROOT/$kept_python" "$ROOT/python"; fi
        "$ROOT/python/bin/python3" -I "$ROOT/app/$PREVIOUS/launcher/start.pyw" "$@" --rolled-back "$VERSION"
        status=$?
      fi
    fi
  elif [ "$CONFIRM_CORE" = 1 ] && [ -n "$TRIAL_NONCE" ]; then
    confirm_core "$TRIAL_NONCE"
  fi
  return "$status"
}

group_alive() {
  [ -n "$EPID" ] || return 1
  kill -0 -- "-$EPID" 2>/dev/null || kill -0 "-$EPID" 2>/dev/null
}

signal_group() {
  [ -n "$EPID" ] || return 0
  kill -s "$1" -- "-$EPID" 2>/dev/null || kill -s "$1" "-$EPID" 2>/dev/null
}

on_signal() {
  STOPPED=1
  signal_group TERM
}

stop_electron() {
  signal_group TERM
  waited=0
  while group_alive && [ "$waited" -lt 12 ]; do
    sleep 0.25
    waited=$((waited + 1))
  done
  if group_alive; then signal_group KILL; fi
  wait "$RUNNER" 2>/dev/null
}

runner_alive() {
  kill -0 "$RUNNER" 2>/dev/null || return 1
  if [ -r "/proc/$RUNNER/status" ] && grep -q '^State:[[:space:]]*Z' "/proc/$RUNNER/status" 2>/dev/null; then return 1; fi
  return 0
}

electron_outcome() {
  if [ -e "$MARKER" ]; then OUTCOME=confirmed; return 0; fi
  if [ "$STOPPED" -eq 1 ]; then OUTCOME=stopped; return 0; fi
  if [ -e "$EXITED" ] || ! runner_alive; then
    sleep 0.05
    if [ -e "$MARKER" ]; then OUTCOME=confirmed; return 0; fi
    code=$(cat "$EXITED" 2>/dev/null)
    OUTCOME="exit:${code:-255}"
    return 0
  fi
  if [ $(( $(now_ms) - BEGAN )) -ge "$LIMIT" ]; then OUTCOME=timeout; return 0; fi
  return 1
}

electron_failed() {
  reason=$1
  shift
  health_update "$SHELL_ID" no
  say "wrapper: electron start failed reason=$reason shell=$SHELL_ID"
  if [ -n "$TRIAL_NONCE" ]; then
    if wait_lock_free; then
      if journal_check && [ "$J_STATE" = applied ] && [ "$J_NONCE" = "$TRIAL_NONCE" ]; then
        revert_journal "$reason"
        start_rolled "$J_TO_APP" "$@"
      fi
      say "wrapper: not reverted: the journal changed during the start"
    else
      say "wrapper: revert skipped, lock held"
    fi
  elif [ "$HOP" -eq 1 ]; then
    say "wrapper: the previous launcher failed too; opening Tk"
  elif [ -e "$TRIAL" ]; then
    say "wrapper: no revert for this start; opening Tk once"
  else
    say "wrapper: no update trial; opening Tk once"
  fi
  run_tk "$@"
  exit $?
}

run_electron() {
  nonce=$TRIAL_NONCE
  [ -n "$nonce" ] || nonce=$(new_nonce)
  LIMIT=${NX2SARIA_CONFIRM_MS:-45000}
  case "$LIMIT" in ''|*[!0-9]*) LIMIT=45000 ;; esac
  MARKER="$DATA/ready/$nonce"
  EXITED="$DATA/ready/$nonce.exit"
  PIDFILE="$DATA/ready/$nonce.pid"
  health_read
  streak=0
  if [ "$H_SHELL" = "$SHELL_ID" ]; then streak=$H_STREAK; fi
  log_start " confirm_ms=$LIMIT streak=$streak"
  if ! mkdir -p "$DATA/ready" 2>/dev/null; then
    say "wrapper: cannot create data/ready; opening Tk"
    run_tk "$@"
    exit $?
  fi
  rm -f "$MARKER" "$EXITED" "$PIDFILE"
  BEGAN=$(now_ms)
  (
    NX2SARIA_READY_FILE="$MARKER" NX2SARIA_ENTRY="$ROOT/nx2saria-launcher" \
      setsid sh -c 'echo $$ > "$1"; shift; exec "$@"' sh "$PIDFILE" \
      "$ROOT/shell/$SHELL_ID/NX2Saria-Electron" "$ROOT/app/$VERSION/electron" "$@"
    code=$?
    printf '%s\n' "$code" > "$EXITED.tmp" && mv "$EXITED.tmp" "$EXITED"
  ) &
  RUNNER=$!
  waited=0
  while [ ! -s "$PIDFILE" ] && [ "$waited" -lt 40 ]; do
    sleep 0.05
    waited=$((waited + 1))
  done
  EPID=$(cat "$PIDFILE" 2>/dev/null)
  trap on_signal INT TERM HUP
  until electron_outcome; do sleep 0.2; done
  if [ "$OUTCOME" != confirmed ]; then
    stop_electron
    trap - INT TERM HUP
    rm -f "$MARKER" "$EXITED" "$PIDFILE"
    if [ "$OUTCOME" = stopped ]; then exit 143; fi
    electron_failed "$OUTCOME" "$@"
  fi
  millis=$(( $(now_ms) - BEGAN ))
  case $(head -c 4 "$MARKER" 2>/dev/null) in
    busy)
      say "wrapper: electron up in $millis ms but another launcher holds the lock: nothing committed" ;;
    *)
      if [ -n "$TRIAL_NONCE" ]; then
        commit_trial "$nonce" "$millis"
      else
        say "wrapper: electron start confirmed in $millis ms"
      fi
      health_update "$SHELL_ID" yes ;;
  esac
  while [ ! -e "$EXITED" ] && runner_alive; do sleep 1; done
  wait "$RUNNER" 2>/dev/null
  code=$(cat "$EXITED" 2>/dev/null)
  trap - INT TERM HUP
  rm -f "$MARKER" "$EXITED" "$PIDFILE"
  exit "${code:-0}"
}

begin_start() {
  select_ui "$@"
  case "$CHOICE" in
    electron)
      run_electron "$@" ;;
    ask)
      log_start ""
      CONFIRM_CORE=1
      run_tk "$@" --offer-electron
      exit $? ;;
    *)
      log_start ""
      CONFIRM_CORE=1
      run_tk "$@"
      exit $? ;;
  esac
}

start_rolled() {
  from=$1
  shift
  HOP=1
  remaining=$#
  while [ "$remaining" -gt 0 ]; do
    arg=$1
    shift
    remaining=$((remaining - 1))
    case "$arg" in
      --continue-update|--rolled-back) if [ "$remaining" -gt 0 ]; then shift; remaining=$((remaining - 1)); fi ;;
      --continue-update=*|--rolled-back=*) ;;
      *) set -- "$@" "$arg" ;;
    esac
  done
  begin_start "$@" --rolled-back "$from"
}

VERSION=$(cat "$ROOT/app/current.txt") || exit 1
recover_journal
swap_runtime
if [ -n "$ROLLED_BACK" ]; then
  start_rolled "$ROLLED_BACK" "$@"
fi
begin_start "$@"
'''


LAUNCHER_STATE = ('shell', 'data/launcher-ui.json', 'data/update-trial.txt', 'data/ready')


def _xdg(name, fallback):
    value = os.environ.get(name, '')
    path = Path(value) if value else Path(fallback)
    return path if path.is_absolute() else Path(fallback)


def _config():
    cfg_home = _xdg('XDG_CONFIG_HOME', Path.home() / '.config')
    for brand in ('nx2saria', 'nx2navi'):
        path = cfg_home / brand / 'appimage.json'
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            continue
    return {}


def _log(root, message):
    path = root / 'data' / 'logs' / 'launcher.log'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as stream:
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from private_paths import shorten
                message = shorten(message)
            except Exception:
                pass
            stream.write(f'{time.strftime("%H:%M:%S")} {message[:380]}\n')
    except OSError:
        pass


def _version_key(value):
    try:
        base, _, rc = value.partition('-rc.')
        stable = tuple(int(part) for part in base.split('.'))
        return (*stable, 0, int(rc)) if rc else (*stable, 1, 0)
    except ValueError:
        return ()


def install(bundle):
    bundle = Path(bundle).resolve()
    data_home = _xdg('XDG_DATA_HOME', Path.home() / '.local' / 'share')
    root = data_home / 'nx2saria'
    app = bundle / 'usr' / 'kit'
    py = bundle / 'usr' / 'python'
    version = (app / 'VERSION').read_text(encoding='utf-8').strip()
    identity = _appimage_identity()
    if identity and _already_installed(root, app, py, version, identity):
        entry = root / 'app' / version / 'launcher' / 'start.pyw'
        pyexe = root / 'python' / 'bin' / 'python3'
        _log(root, f'AppImage: {version} already installed')
        return root, pyexe, entry
    lock_path = root / 'data' / 'launcher.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_path.open('a+')
    import fcntl
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as e:
        lock.close()
        message = 'Close the NX2Saria launcher before repairing it with the AppImage, then try again.'
        _log(root, f'AppImage install refused: {message}')
        raise RuntimeError(message) from e
    try:
        return _install(bundle, root)
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def _install(bundle, root):
    bundle = Path(bundle).resolve()
    app = bundle / 'usr' / 'kit'
    py = bundle / 'usr' / 'python'
    version = (app / 'VERSION').read_text(encoding='utf-8').strip()
    if not (app / 'launcher' / 'start.pyw').is_file() or not (py / 'bin' / 'python3').is_file():
        raise RuntimeError('The AppImage does not carry the launcher and Python runtime.')
    target = root / 'app' / version
    stage = root / 'app' / f'{version}.part'
    backup = root / 'app' / f'{version}.old'
    live_python = root / 'python'
    py_stage = root / 'python.new'
    old_python = root / 'python.old'
    data_home = _xdg('XDG_DATA_HOME', Path.home() / '.local' / 'share')
    apps = data_home / 'applications'
    try:
        current_version = (root / 'app' / 'current.txt').read_text(encoding='utf-8').strip()
        installed = root / 'app' / current_version
        current_ok = (installed / 'VERSION').read_text(encoding='utf-8').strip() == current_version
        current_ok &= (root / 'python' / 'bin' / 'python3').is_file()
    except OSError:
        current_version, current_ok = '', False
    if current_ok and _version_key(current_version) > _version_key(version):
        entry = installed / 'launcher' / 'start.pyw'
        if not entry.is_file():
            raise RuntimeError('A newer launcher version is selected but is incomplete; repair it with the latest AppImage.')
        _write_desktop(root, apps)
        _log(root, f'AppImage older than installed {current_version}; repaired desktop shortcut only')
        message = f'NX2Saria {current_version} is newer than this AppImage ({version}). The existing installation was kept.'
        if shutil.which('kdialog'):
            subprocess.run(['kdialog', '--sorry', message, '--title', 'NX2Saria'])
        elif shutil.which('zenity'):
            subprocess.run(['zenity', '--warning', '--title=NX2Saria', f'--text={message}'])
        return root, root / 'python' / 'bin' / 'python3', entry
    _write_wrapper(root)
    if not target.exists() and backup.exists():
        os.replace(backup, target)
    if not live_python.exists() and old_python.exists():
        os.replace(old_python, live_python)
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    for name in ('launcher', 'recomp', 'runtime', 'tools', 'bin', 'prompt-art', 'toolchain'):
        src = app / name
        if src.is_dir():
            shutil.copytree(src, stage / name)
    for name in ('VERSION', 'LICENSE', 'LICENSE-ADDITIONS', 'THIRD_PARTY_NOTICES.md', 'nx2saria.ini.example'):
        src = app / name
        if src.is_file():
            shutil.copy2(src, stage / name)
    shutil.rmtree(py_stage, ignore_errors=True)
    shutil.copytree(py, py_stage, symlinks=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target_moved = target_installed = python_moved = python_installed = False
    try:
        shutil.rmtree(backup, ignore_errors=True)
        if target.exists():
            os.replace(target, backup)
            target_moved = True
        os.replace(stage, target)
        target_installed = True
        shutil.rmtree(old_python, ignore_errors=True)
        if live_python.exists():
            os.replace(live_python, old_python)
            python_moved = True
        os.replace(py_stage, live_python)
        python_installed = True
        current_tmp = root / 'app' / 'current.txt.tmp'
        current_tmp.write_text(version + '\n', encoding='utf-8')
        os.replace(current_tmp, root / 'app' / 'current.txt')
    except BaseException:
        if target_installed:
            shutil.rmtree(target, ignore_errors=True)
        if target_moved and backup.exists():
            os.replace(backup, target)
        if python_installed:
            shutil.rmtree(live_python, ignore_errors=True)
        if python_moved and old_python.exists():
            os.replace(old_python, live_python)
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(py_stage, ignore_errors=True)
        raise
    trial, touched = _settle_trial(root, version)
    shutil.rmtree(backup, ignore_errors=True)
    shutil.rmtree(old_python, ignore_errors=True)
    (root / 'app' / 'previous.txt').unlink(missing_ok=True)
    cfg = _config()
    launcher_settings = root / 'data' / 'launcher.json'
    try:
        settings = json.loads(launcher_settings.read_text(encoding='utf-8'))
        if not isinstance(settings, dict):
            raise ValueError('launcher settings are not an object')
    except (OSError, ValueError):
        if launcher_settings.exists():
            launcher_settings.replace(launcher_settings.with_suffix('.json.bad'))
        settings = {}
    legacy_dump = cfg.get('nup', cfg.get('dump', ''))
    settings.setdefault('dump', legacy_dump)
    settings.setdefault('game_dir', cfg.get('out', ''))
    if not settings.get('dump'):
        settings['dump'] = legacy_dump
    if not settings.get('game_dir'):
        settings['game_dir'] = cfg.get('out', '')
    launcher_settings.parent.mkdir(parents=True, exist_ok=True)
    launcher_settings.write_text(json.dumps(settings, indent=1) + '\n', encoding='utf-8')
    legacy_data = data_home / 'nx2navi' / 'pydeps'
    new_deps = root / 'pydeps'
    if legacy_data.is_dir() and not new_deps.exists():
        shutil.copytree(legacy_data, new_deps)
    icon = root / 'nx2saria.png'
    bundled_icon = bundle / 'nx2saria.png'
    pyexe = root / 'python' / 'bin' / 'python3'
    entry = target / 'launcher' / 'start.pyw'
    _write_desktop(root, apps)
    if bundled_icon.is_file():
        _replace_if_different(icon, bundled_icon.read_bytes(), 0o644)
    _write_install_manifest(root, app, py, version, _appimage_identity())
    _log(root, f'AppImage installed launcher {version} in {root}')
    kept = [name for name in LAUNCHER_STATE if (root / name).exists() and name not in touched]
    if kept:
        _log(root, f'AppImage install left {len(kept)} Electron launcher items as they were: {", ".join(kept)}')
    if cfg:
        _log(root, 'Adopted existing AppImage settings for dump and game folder')
    return root, pyexe, entry


def _settle_trial(root, version):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from launcher import activation
    from launcher.paths import Layout
    layout = Layout(root=root, app=root / 'app' / version)
    try:
        return activation.settle_install(layout, version, lambda message: _log(root, message))
    except (OSError, activation.JournalError) as e:
        why = f'{type(e).__name__}: {e}'[:200]
        _log(root, f'appimage: settle failed: {why}; the start script settles at the next start')
    _set_aside_waiting(root)
    return 'failed', ('shell', 'data/update-trial.txt')


def _set_aside_waiting(root):
    waiting = root / 'python.next'
    if not waiting.exists():
        return
    aside = root / f'python.failed-{time.time_ns()}'
    try:
        os.replace(waiting, aside)
    except OSError as e:
        _log(root, f'appimage: python.next could not be set aside: {type(e).__name__}')
        return
    _log(root, f'appimage: python.next set aside as {aside.name}')


def _write_wrapper(root):
    wrapper = root / 'nx2saria-launcher'
    staged = wrapper.with_name(wrapper.name + '.new')
    staged.write_text(WRAPPER, encoding='utf-8')
    staged.chmod(0o755)
    os.replace(staged, wrapper)


def _write_desktop(root, apps):
    apps.mkdir(parents=True, exist_ok=True)
    icon = root / 'nx2saria.png'
    wrapper = root / 'nx2saria-launcher'
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from appimage_gui import exec_quote
    desktop = ('[Desktop Entry]\nType=Application\nName=NX2Saria\n'
               f'Icon={icon}\n'
               f'Exec={exec_quote(wrapper)}\nTerminal=false\nCategories=Game;\n')
    _replace_if_different(apps / 'nx2saria.desktop', desktop.encode('utf-8'), 0o644)


def _replace_if_different(path, content, mode=0o644):
    path = Path(path)
    try:
        if path.read_bytes() == content:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + '.new')
    staged.write_bytes(content)
    staged.chmod(mode)
    os.replace(staged, path)
    return True


def _appimage_identity():
    source = os.environ.get('APPIMAGE', '')
    if not source:
        return None
    try:
        path = Path(source).resolve(strict=True)
        info = path.stat()
        if not path.is_file():
            return None
        return {'path': str(path), 'device': info.st_dev, 'inode': info.st_ino,
                'size': info.st_size, 'mtime_ns': info.st_mtime_ns}
    except OSError:
        return None


def _inventory(root, names=None):
    root = Path(root)
    files = []
    paths = [root / name for name in names] if names is not None else [root]
    for path in paths:
        if path.is_file():
            if path.suffix not in ('.pyc', '.pyo') and '__pycache__' not in path.parts:
                files.append([path.relative_to(root).as_posix(), path.stat().st_size])
        elif path.is_dir():
            files.extend([child.relative_to(root).as_posix(), child.stat().st_size]
                         for child in path.rglob('*') if child.is_file()
                         and '__pycache__' not in child.relative_to(root).parts
                         and child.suffix not in ('.pyc', '.pyo'))
    return sorted(files)


def _install_manifest(root):
    try:
        value = json.loads((Path(root) / 'data' / 'appimage-install.json').read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def _write_install_manifest(root, app, py, version, identity):
    value = {'version': version, 'appimage': identity,
             'app': _inventory(app, ('launcher', 'recomp', 'runtime', 'tools', 'bin', 'prompt-art', 'toolchain',
                                     'VERSION', 'LICENSE', 'LICENSE-ADDITIONS', 'THIRD_PARTY_NOTICES.md',
                                     'nx2saria.ini.example')),
             'python': _inventory(py)}
    _replace_if_different(Path(root) / 'data' / 'appimage-install.json',
                          (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8'))


def _already_installed(root, app, py, version, identity):
    manifest = _install_manifest(root)
    if not manifest or manifest.get('version') != version or manifest.get('appimage') != identity:
        return False
    target = Path(root) / 'app' / version
    live_python = Path(root) / 'python'
    if not (target / 'launcher' / 'start.pyw').is_file() or not (live_python / 'bin' / 'python3').is_file():
        return False
    app_names = ('launcher', 'recomp', 'runtime', 'tools', 'bin', 'prompt-art', 'toolchain',
                 'VERSION', 'LICENSE', 'LICENSE-ADDITIONS', 'THIRD_PARTY_NOTICES.md', 'nx2saria.ini.example')
    return (manifest.get('app') == _inventory(app, app_names) == _inventory(target, app_names)
            and manifest.get('python') == _inventory(py) == _inventory(live_python))


def main():
    data_home = _xdg('XDG_DATA_HOME', Path.home() / '.local' / 'share')
    root = data_home / 'nx2saria'
    try:
        bundle = Path(sys.argv[1])
        root, py, entry = install(bundle)
    except Exception as e:
        message = str(e)
        _log(root, f'AppImage installer failed: {type(e).__name__}: {message}')
        if shutil.which('kdialog'):
            subprocess.run(['kdialog', '--error', message, '--title', 'NX2Saria'])
        elif shutil.which('zenity'):
            subprocess.run(['zenity', '--error', '--title=NX2Saria', f'--text={message}'])
        else:
            print(message, file=sys.stderr)
        return 1
    source = Path(os.environ.get('APPIMAGE', bundle)).resolve().parent
    try:
        os.execv(str(py), [str(py), '-I', str(entry), '--from', str(source)])
    except OSError as e:
        _log(root, f'AppImage launcher start failed: {type(e).__name__}: {e}')
        print(f'Could not start the installed NX2Saria launcher: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    main()
