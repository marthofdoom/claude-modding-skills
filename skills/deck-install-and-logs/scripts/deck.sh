#!/usr/bin/env bash
# Install files on a Steam Deck over SSH, or fetch logs from it.
#   deck.sh install <ssh-host> <remote-dir> <file>...
#   deck.sh logs    <ssh-host> <local-dir>  <remote-log>...
# DECK_WAIT = seconds to wait for the Deck to wake (default 0). DECK_GAME = extended regex of the game's program names.
set -euo pipefail
[ $# -ge 4 ] || { sed -n 2,5p "$0"; exit 2; }
CMD=$1; HOST=$2; DIR=$3; shift 3
GAME=${DECK_GAME:-SkyrimSE\.exe|Starfield\.exe|skse64_loader\.exe|sfse_loader\.exe}
OPT=(-o ConnectTimeout=10 -o BatchMode=yes)
remote() { ssh "${OPT[@]}" "$HOST" "bash -s -- $(printf '%q ' "$@")"; }
END=$(( $(date +%s) + ${DECK_WAIT:-0} ))
until ssh "${OPT[@]}" "$HOST" true 2>/dev/null </dev/null; do
  [ "$(date +%s)" -lt "$END" ] || { echo "DECK: $HOST does not answer (asleep?)" >&2; exit 3; }
  sleep 15
done
game_closed() {
  # Only the program's own name counts: launchers, editors and searches may mention the game in their arguments.
  local out
  out=$(remote "$GAME" <<'R'
for c in /proc/[0-9]*/cmdline; do
  IFS= read -r -d '' a < "$c" 2>/dev/null || continue
  a=${a##*/}; a=${a##*\\}
  if printf '%s\n' "$a" | grep -qiE -- "^($1)$"; then echo "$a (process $(basename "$(dirname "$c")"))"; fi
done 2>/dev/null
echo checked
R
  ) || { echo "DECK: could not check for a running game" >&2; exit 3; }
  [ "$out" = checked ] || { echo "DECK: the game is running, nothing installed: ${out%checked}" >&2; exit 4; }
}
case $CMD in
install)
  for f in "$@"; do [ -f "$f" ] || { echo "DECK: no file $f" >&2; exit 2; }; done
  game_closed
  STAMP=$(date +%Y%m%d-%H%M%S)
  remote "$DIR" <<<'[ -d "$1" ] || { echo "DECK: no folder $1" >&2; exit 2; }'
  for f in "$@"; do
    n=$(basename "$f"); want=$(sha256sum "$f" | cut -d' ' -f1)
    ssh "${OPT[@]}" "$HOST" "cat > $(printf %q "$DIR/.$n.incoming")" < "$f"
    remote "$DIR" "$n" "$want" <<<'[ "$(sha256sum "$1/.$2.incoming" | cut -d" " -f1)" = "$3" ] || { rm -f "$1/.$2.incoming"; echo "DECK: upload of $2 is damaged" >&2; exit 5; }'
  done
  game_closed
  for f in "$@"; do
    n=$(basename "$f"); want=$(sha256sum "$f" | cut -d' ' -f1)
    remote "$DIR" "$n" "$want" "$STAMP" <<'R'
set -e
b="$HOME/.local/share/mod-backups/$4"; mkdir -p "$b"
if [ -f "$1/$2" ]; then cp -p "$1/$2" "$b/"; echo "$1/$2" >> "$b/FROM"; echo "DECK: old $2 kept in $b"; fi
mv -f "$1/.$2.incoming" "$1/$2"
[ "$(sha256sum "$1/$2" | cut -d" " -f1)" = "$3" ] || { echo "DECK: $2 differs after the swap" >&2; exit 5; }
echo "DECK: $2 installed $3"
R
  done ;;
logs)
  mkdir -p "$DIR"; { echo "here  $(date)"; echo "there $(ssh "${OPT[@]}" "$HOST" date </dev/null)"; } | tee "$DIR/clocks.txt"
  for r in "$@"; do
    n=$(basename "$r"); [ ! -e "$DIR/$n" ] || { echo "DECK: $DIR/$n exists, use a new folder" >&2; exit 2; }
    ssh "${OPT[@]}" "$HOST" "cat -- $(printf %q "$r")" </dev/null > "$DIR/$n.part" && mv "$DIR/$n.part" "$DIR/$n"
    ssh "${OPT[@]}" "$HOST" "stat -c '%y %s %n' -- $(printf %q "$r")" </dev/null | tee -a "$DIR/clocks.txt"
  done ;;
*) sed -n 2,5p "$0"; exit 2 ;;
esac
