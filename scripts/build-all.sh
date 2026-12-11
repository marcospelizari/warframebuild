#!/usr/bin/env bash
# After a merge to master: turn GitHub's build-all run (wiki buildAll_10 §6) into the local
# release and upload it back as the next run's input. Safe to run again after a stop: a
# finished step is skipped. Extra arguments go to `wfb build-all` (e.g. --accept-flags, or
# --reseed after a manual reseed run).
#
# Needs: gh (logged in, write access to the mirror), WFB_GITHUB_REPO=owner/name, and the
# `build-data` tag on the mirror (pushed from GitLab once). Not for --rivens: the GitHub run
# searches without it, so step 2 would stop on a key mismatch.
set -euo pipefail
cd "$(dirname "$0")/.."

REPO="${WFB_GITHUB_REPO:?set WFB_GITHUB_REPO to the GitHub mirror, owner/name}"
TAG=build-data
WFB=(nice -n 19 env "UV_PROJECT_ENVIRONMENT=$HOME/.cache/warframebuild-pypy"
  uv run --frozen --python pypy3.12 wfb build-all)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

todo() { "${WFB[@]}" --plan "$@" | sed -n 's/^todo=//p'; }

upload() {
  local id
  id=$(cat cache/releases/current)
  local costs=()
  [[ -f cache/releases/costs.json ]] && costs=(releases/costs.json) # shard weights (G167)
  tar -czf "$work/release.tar.gz" -C cache releases/current "releases/$id" "${costs[@]}"
  gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 ||
    gh release create "$TAG" -R "$REPO" --verify-tag --title "Build data" \
      --notes "The current build-all release, input of the next GitHub build-all run."
  gh release upload "$TAG" "$work/release.tar.gz" -R "$REPO" --clobber
  echo "uploaded release $id"
}

if ! gh release view "$TAG" -R "$REPO" --json assets -q '.assets[].name' 2>/dev/null |
  grep -qx release.tar.gz; then
  echo "== first run: the current release goes to GitHub as the input"
  upload
  echo "now start a run: GitHub, Actions, build-all, Run workflow; then run this again"
  exit 0
fi

echo "== 1. this commit is GitHub's master"
head=$(git rev-parse HEAD)
remote=$(gh api "repos/$REPO/commits/master" -q .sha)
if [[ "$head" != "$remote" ]]; then
  echo "stop: local HEAD $head, GitHub master $remote (merge, pull, wait for the mirror)" >&2
  exit 1
fi

echo "== 2. GitHub's builds"
if [[ "$(todo "$@")" != 0 ]]; then
  run=$(gh run list -R "$REPO" -w build-all.yml -c "$head" -L 1 --json databaseId -q '.[0].databaseId')
  if [[ -z "$run" ]]; then
    echo "stop: weapons to search but no build-all run for $head (start one on GitHub)" >&2
    exit 1
  fi
  if ! gh run watch "$run" -R "$REPO" --exit-status >/dev/null; then
    echo "stop: run $run failed (a shard hit its time limit?): on GitHub, Re-run failed jobs;" \
      "a re-run shard resumes from its uploaded builds; then run this again" >&2
    exit 1
  fi
  gh run download "$run" -R "$REPO" -D "$work/runs"
  for shard in "$work"/runs/shard-*/; do
    cp -a "$shard." cache/releases/
  done
  left=$(todo "$@")
  if [[ "$left" != 0 ]]; then
    echo "stop: $left weapons still to search after the download (inputs differ from GitHub's)" >&2
    exit 1
  fi
fi

echo "== 3. release (no search: resumes GitHub's builds; stops on weird builds)"
"${WFB[@]}" --workers 6 "$@"

echo "== 4. upload as the next run's input"
upload
