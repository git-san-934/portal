# ここに SBI のスクリーナー CSV をアップロードします

GitHub の「Add file → Upload files」でこのフォルダに CSV を入れると、
GitHub Actions(`SBIスクリーナー データ取り込み`)が自動で JSON に変換し、
`sbi-screener/data/` を更新して、このフォルダからは消します。

ファイル名はそのまま(`screener_result (1).csv` など)で大丈夫です。
日付をつけたいときは `2026-12-14.csv` のようにファイル名に入れると、その日のデータとして保存します。
