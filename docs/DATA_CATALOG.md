# 競輪データ総合台帳（2026-11-26 棚卸し）

**最初にこのページを読む。** 原本は既存リポジトリに残し、ここを横断検索の入口とする。機械可読索引は [config/data_catalog.json](../config/data_catalog.json)。

## 主要資産

| データ | 期間 | レース数 | 状態 | 保存先 |
|---|---|---:|---|---|
| 3連単・3連複（統合済み） | 2021-01-01〜2026-06-30 | 78,024 | ready | [keirin-market-analysis-](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/odds_only) |
| 全券種暗号化オッズ（上半期まで） | 2021-01-01〜2026-06-30 | 134,336以上 | encrypted | [keirin-market-analysis-](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/odds_ciphertext) |
| 全券種暗号化オッズ（2026年7〜10月） | 2026-07-01〜2026-10-31 | 8,119 | encrypted | [keirin-market-analysis-](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/data/odds-2026-jul-oct/data/odds_h2_2026_encrypted/all_bets) |
| 着順結果（上位3着） | 2021-01-01〜2026-06-30 | 136,906 | ready | [keirin-market-analysis-](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/result_universe_v2/combined) |
| 選手詳細・レース履歴 | 2025-01-01〜2026-10-31 | 45,680 | ready | [keirin-market-analysis-](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/rider_condition_2025_202610_full) |
| F1 出走表・着順・払戻 | 2025年〜2026年（一部） | 15,706 | ready | [F1](https://github.com/yuhevita-wq/F1/tree/main/data/ready) |
| F2 出走表・着順・払戻 | 2025年〜2026年（一部） | 22,816 | ready | [F2](https://github.com/yuhevita-wq/F2/tree/main/data/ready) |
| G3 出走表・着順・払戻・3連単/3連複 | 2022年〜2026年6月 | 9,167 | ready | [G3](https://github.com/yuhevita-wq/G3/tree/main/data/ready) |
| G1/G2 原本ZIP | 2021〜2025年 | 未集計 | source | [keirin-market-analysis-](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/grade_races/g1g2) |

暗号化オッズ合計は **142,455R以上**。3連単・3連複の78,024Rは重複するため加算禁止。7〜10月の暗号化原本は main にない。指定ブランチを使う。全項目が揃う一意レース数は未確定。

## 目的別の入口

- オッズのみ: `odds.final.trio_trifecta`。ワイド等は `odds.encrypted.historical` と `odds.encrypted.2026h2`。
- 着順: `results.podium`（上半期まで）。2026年7〜10月は `riders.history` とF1/F2原本等を照合。
- 選手・ライン・払戻: `riders.history`、開催別SQLite（F1/F2/G3）、足りない項目は原本entries/payoutsへ。
- G1/G2: `grade.g1g2`。2026年は補完原本を確認すること。

## 原本・旧研究の所在

| ID | 保存先 | 内容 |
|---|---|---|
| `raw.a12` | [A級1・2班 原本](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/a_class_12) | F1/F2 SQLite等と重複。2026年末尾は部分期間。races/entries/results/payouts単位。 |
| `raw.a3` | [A級3班 原本](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/a3_challenge) | F2と重複。全期間網羅ではない。 |
| `raw.s2025` | [S級F1 原本 2025](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/2025/s_class_f1_all_parts) | F1 SQLiteと重複。ライン列は原本のentries.csv。 |
| `raw.s2026h1` | [S級F1 原本 2026上半期](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/2026_h1/s_class_f1_all) | F1 SQLiteと重複。ライン列は原本のentries.csv。 |
| `raw.s2026summer` | [S級F1 原本 2026夏季](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/2026_future_block1/s_class_f1_20260701_20260830) | F1 SQLiteと重複。races/entries/results/payouts。 |
| `raw.rider_backfill` | [2026年選手補完原本](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/rider_condition_2026_backfill) | 選手詳細統合済みデータと重複。ライン確認等に使用。 |
| `raw.rider_gap` | [2026年7〜10月欠損補完原本](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/rider_condition_gap_2026) | batch/supplement別。重複あり。 |
| `raw.odds_batches` | [3連単・3連複の追加取得原本](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/odds_universe_v1) | 統合済みオッズと重複。7月の既存80Rもここ。 |
| `raw.unarchived` | [未保存レース回収バッチ](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/unarchived_races_v1) | 統合結果・オッズと重複する可能性。 |
| `raw.calendar` | [全国開催観測カレンダー](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/nationwide_calendar) | 観測リンク一覧、全国完全性の証明ではない。 |
| `legacy.odds_path` | [オッズ時系列収集の案内](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/research/odds_path_archive) | READMEに2車複・2車単・3連複のdraft release保管方式。実データの現存・件数は未確認。 |
| `legacy.keirin` | [旧競輪予測のバックアップ](https://github.com/yuhevita-wq/keirin/tree/master/data/backup) | 予測履歴等。実レース原本として使わない。 |
| `legacy.haruq` | [ハルキュー研究スナップショット](https://github.com/yuhevita-wq/haruq/tree/main/research_snapshots) | 本番コードと研究履歴。原本データの全量は未確認。 |
| `legacy.ura` | [裏ハルキュー成果物](https://github.com/yuhevita-wq/ura-haruq/tree/main/artifacts) | モデル/条件の成果物。原本と区別。 |
| `legacy.benter` | [ベンター系研究レポート](https://github.com/yuhevita-wq/keirinn-bennta-/tree/main/reports) | モデル・評価レポート。原本と区別。 |
| `legacy.predictor` | [旧AIデータ取得コード](https://github.com/yuhevita-wq/keirin-ai-predictor/tree/master/data) | ソースコード。GitHub外のDBは未監査。 |

## アクセス

```sh
python scripts/catalog.py list
python scripts/catalog.py show odds.encrypted.2026h2
python scripts/catalog.py files grade.f1
python scripts/catalog.py fetch grade.f1 f1_2025.sqlite.gz --out ./local_data
````

`files` はGitHubの現在のディレクトリ情報を参照する。 `fetch` は既知ファイルだけを指定先に保存する（復号はしない）。元データには書き込まない。

## 監査・更新ルール

- 各資産は重複するため合計しない
- readyは読み出せる意味。学習に使うにはrace_idで照合し、欠損・時点を監査する
- encryptedは復号前の保管数。秘密鍵をGitHubに置かない
- referenceは原本データ未確認または研究成果物
- 確定オッズは締切前の値ではない
- 本番サイト・既存学習モデル・既存原本は変更しない
- 数値は2026-11-26時点の監査・実行ログのスナップショット。新規収集のたびに最新監査と照合し更新する。
- `race_id` を主キー、出走は `race_id + car_no`、オッズは `race_id + bet_type + selection + odds_time`。日付は開催初日と開催日目から確認。選手IDの暫定キーに注意。
- 取得済み・暗号化・復号済み・照合済みを区別し、欠損を0で埋めない。
- 旧原本・サイト・モデルは変更しない。外部DB、非公開リリース、全ファイルの行単位監査は未実施。

## 根拠リンク

- 3連単・3連複（統合済み）: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/audits/odds_only_export.json)
- 全券種暗号化オッズ（上半期まで）: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/audits/odds_seven_bet_archive_count.json)
- 全券種暗号化オッズ（2026年7〜10月）: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/data/odds-2026-jul-oct/data/odds_h2_2026_encrypted/audit)
- 着順結果（上位3着）: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/audits/result_universe_merged_v2.json)
- 選手詳細・レース履歴: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/rider_condition_2025_202610_full/summary.json)
- F1 出走表・着順・払戻: [監査・原本説明](https://github.com/yuhevita-wq/F1/tree/main/reports/ingestion)
- F2 出走表・着順・払戻: [監査・原本説明](https://github.com/yuhevita-wq/F2/tree/main/reports/ingestion)
- G3 出走表・着順・払戻・3連単/3連複: [監査・原本説明](https://github.com/yuhevita-wq/G3/tree/main/reports/ingestion)
- G1/G2 原本ZIP: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/grade_races/g1g2/RESCUE_STATUS_2026-09-06.md)
- S級F1 原本 2026夏季: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/data/2026_future_block1/s_class_f1_20260701_20260830/summary.json)
- オッズ時系列収集の案内: [監査・原本説明](https://github.com/yuhevita-wq/keirin-market-analysis-/tree/main/research/odds_path_archive/README.md)
- 2026年7〜10月取得: [実行ログ](https://github.com/yuhevita-wq/keirin-market-analysis-/actions/runs/45543846436)
