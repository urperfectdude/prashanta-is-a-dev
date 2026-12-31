#!/usr/bin/env bash
# Keeps public/audio in step with the assets of the blog-audio GitHub release.
#
#   blog-audio-release.sh pull <expected>             download the files that are listed and exist
#   blog-audio-release.sh push <expected> <complete>  upload new files; when <complete> is "true",
#                                                     also delete files no current post needs
#
# <expected> is the output of generate-audio.py --expected.
set -euo pipefail

TAG=blog-audio
DIR=public/audio

command=$1
expected=$2
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

warn() { echo "::warning::$*"; }

# Writes "name<TAB>size<TAB>state" lines. Returns 2 when there is no release yet.
list_assets() {
  local attempt
  for attempt in 1 2 3; do
    if gh release view "$TAG" --json assets \
      --jq '.assets[] | [.name, .size, .state] | @tsv' >"$work/assets" 2>"$work/error"; then
      return 0
    fi
    if grep -qi 'release not found' "$work/error"; then
      : >"$work/assets"
      return 2
    fi
    sleep $((attempt * ${RETRY_SECONDS:-5}))
  done
  cat "$work/error" >&2
  return 1
}

uploaded_size() {
  awk -F '\t' -v name="$1" '$1 == name && $3 == "uploaded" { print $2 }' "$work/assets"
}

local_size() { wc -c <"$1" | tr -d ' '; }

pull() {
  local status=0 name size
  list_assets || status=$?
  if [ "$status" = 2 ]; then
    echo "No $TAG release yet"
    return 0
  elif [ "$status" != 0 ]; then
    return 1
  fi

  mkdir -p "$DIR"
  while read -r name; do
    [ -n "$name" ] || continue
    size=$(uploaded_size "$name")
    [ -n "$size" ] || continue
    if gh release download "$TAG" --pattern "$name" --dir "$work/files" --clobber </dev/null &&
      [ "$(local_size "$work/files/$name")" = "$size" ]; then
      mv "$work/files/$name" "$DIR/$name"
    else
      warn "Could not download $name"
    fi
  done <"$expected"
}

push() {
  local complete=$1 status=0 failed=0 name rest
  local new=()
  list_assets || status=$?
  if [ "$status" = 1 ]; then return 1; fi

  while read -r name; do
    [ -n "$name" ] && [ -s "$DIR/$name" ] || continue
    [ "$(uploaded_size "$name")" = "$(local_size "$DIR/$name")" ] || new+=("$name")
  done <"$expected"

  if [ "${#new[@]}" -gt 0 ]; then
    if [ "$status" = 2 ]; then
      # GitHub never shows a prerelease as the latest release.
      gh release create "$TAG" --prerelease --latest=false --title "Blog audio" \
        --notes "Generated audio for the blog posts. The deploy workflow manages these files."
    fi
    for name in "${new[@]}"; do
      if gh release upload "$TAG" "$DIR/$name" --clobber </dev/null; then
        echo "Uploaded $name"
      else
        warn "Could not upload $name"
        failed=1
      fi
    done
  fi

  if [ "$complete" != true ] || ! grep -q '\.mp3$' "$expected"; then
    warn "The list of posts is incomplete, so no old audio was deleted"
    return 1
  fi
  while IFS=$'\t' read -r name rest; do
    case "$name" in *.mp3) ;; *) continue ;; esac
    if grep -qxF -- "$name" "$expected"; then continue; fi
    if gh release delete-asset "$TAG" "$name" --yes </dev/null; then
      echo "Deleted $name"
    else
      warn "Could not delete old audio $name"
      failed=1
    fi
  done <"$work/assets"
  return "$failed"
}

case "$command" in
  pull) pull ;;
  push) push "${3:-false}" ;;
  *) echo "unknown command: $command" >&2; exit 2 ;;
esac
