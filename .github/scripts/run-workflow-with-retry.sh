#!/usr/bin/env bash
# ほかのワークフロー(GitHub Pages のデプロイなど)を起動する。GitHub が混雑していて起動に失敗したら、
# 少し待って最大5回までやり直す。
# 使い方: bash .github/scripts/run-workflow-with-retry.sh <ワークフローのファイル名> [ブランチ名(省略時は main)]
set -u

WORKFLOW="$1"
REF="${2:-main}"
MAX=5

for i in $(seq 1 "$MAX"); do
  if gh workflow run "$WORKFLOW" --ref "$REF"; then
    exit 0
  fi
  if [ "$i" -lt "$MAX" ]; then
    wait=$(( i * 10 + RANDOM % 10 ))
    echo "$WORKFLOW の起動に失敗しました($i/$MAX 回目)。${wait} 秒待ってやり直します"
    sleep "$wait"
  fi
done

echo "::error::${MAX} 回やり直しても $WORKFLOW を起動できませんでした"
exit 1
