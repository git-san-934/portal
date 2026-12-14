#!/usr/bin/env bash
# コミット済みのデータを push する。
# 使い方: bash .github/scripts/push-with-retry.sh [ブランチ名(省略時は main)]
#
# いくつものデータ更新が同じ時間帯に push するため、ほかの実行と一瞬ぶつかって
# 「cannot lock ref」「failed to push some refs」で断られることがある。
# そのときは最新を取り込み直して、待ち時間を少しずつ延ばしながら最大5回までやり直す。
# 同じファイルを書き換えた実行とぶつかって自動で合わせられないときは、ここでは直さずに失敗にする
# (自動再実行 auto-rerun.yml が、最新の main からデータを作り直してやり直す)。
set -u

BRANCH="${1:-main}"
MAX=5

for i in $(seq 1 "$MAX"); do
  if git pull --rebase origin "$BRANCH"; then
    if git push origin "HEAD:$BRANCH"; then
      exit 0
    fi
    echo "push が断られました($i/$MAX 回目)"
  else
    git_dir=$(git rev-parse --git-dir)
    if [ -d "$git_dir/rebase-merge" ] || [ -d "$git_dir/rebase-apply" ]; then
      git rebase --abort || true
      echo "::error::ほかの実行が同じファイルを書き換えていて、自動で合わせられませんでした。最新の main から作り直すため失敗にします(自動で再実行されます)"
      exit 1
    fi
    echo "最新の取り込みに失敗しました($i/$MAX 回目)"
  fi
  if [ "$i" -lt "$MAX" ]; then
    wait=$(( i * 10 + RANDOM % 10 ))
    echo "${wait} 秒待ってやり直します"
    sleep "$wait"
  fi
done

echo "::error::${MAX} 回やり直しても push できませんでした(自動で再実行されます)"
exit 1
