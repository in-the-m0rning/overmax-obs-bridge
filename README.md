# overmax-obs-bridge

[Overmax](https://github.com/orphera/overmax) が認識した DJMAX RESPECT V の楽曲情報を、OBS に表示するツールです。

- 曲名・難易度・自己ベスト・ジャケットなどを、プレイに合わせて表示
- リザルト画面で RATE と NEW RECORD を表示し、自己ベストを更新したらスクリーンショットを自動で保存
- プレイごとのスコアと判定数を CSV に記録し、起動してからの累計も表示
- V-Archive のニックネームを設定すると、DJ CLASS と DJ POWER も表示

個人が作った非公式のツールです。DJMAX RESPECT V の開発元・販売元と、Overmax・V-Archive の運営者とは関係ありません。

## 必要なもの

- Windows 10 以降
- Overmax v0.4.1 以降
- OBS

スコアと判定数は、ゲーム画面を読み取って記録します。1920×1080 のボーダーレスかウィンドウで動かしてください（ほかの解像度は未確認です）。

## 使い方

1. [リリース](https://github.com/in-the-m0rning/overmax-obs-bridge/releases/latest)から `overmax_obs_bridge.exe` をダウンロードして、好きなフォルダに置く（設定や記録も、このフォルダに保存されます）
2. Overmax の ⚙ →「詳細」→「配信・外部アプリ連携」で「リアルタイムデータ共有を有効化」をオンにする
3. `overmax_obs_bridge.exe` をダブルクリックで起動する（「Overmax に接続しました」と出れば成功）
4. OBS で「ブラウザ」のソースを追加し、表示したいものの URL・幅・高さを入れる

| 表示するもの | URL | 幅 × 高さ |
| --- | --- | --- |
| 楽曲カード | `http://127.0.0.1:30250/` | 680 × 160 |
| 楽曲情報のパネル | `http://127.0.0.1:30250/panel` | 692 × 216 |
| DJ CLASS のパネル（[設定](#dj-class-と-dj-power-を表示する)が必要） | `http://127.0.0.1:30250/djclass` | 440 × 216 |
| 累計のパネル（起動してからのノート数・RATE・判定の割合） | `http://127.0.0.1:30250/session` | 440 × 216 |

縦画面用のパネル、Windows 風の見た目、テキスト・画像のソースもあります（→ [パネルの一覧](docs/panels.md)）。

新しい版にするときは、ブリッジを終了してから exe だけを上書きします。ウイルス対策ソフトに止められるときなど、exe を使わない場合は [Python でも動かせます](docs/setup.md#python-で動かす)。

## 設定（任意）

設定ファイルは exe と同じフォルダに置き、UTF-8 で保存します（メモ帳の既定の保存で OK）。書き換えたら、ブリッジを起動し直してください。

### DJ CLASS と DJ POWER を表示する

`varchive.json` という名前のファイルを作り、V-Archive のニックネームを書きます（→ [詳しい説明](docs/djclass.md)）。

```json
{ "nickname": "V-Archiveのニックネーム" }
```

### Overmax も一緒に起動する

ブリッジを一度起動するとできる `bridge.ini` に、`overmax.exe` のあるフォルダを書きます（→ [詳しい説明](docs/setup.md#overmax-を一緒に起動する)）。

```ini
[bridge]
overmax_dir = D:\Games\overmax
```

## 困ったとき

- **「Overmax に接続できません」と出る**: 「使い方」の 2 の設定がオンになっているか確認してください
- **リザルト画面で表示が切り替わらない・スコアが記録されない**: Steam の FPS 表示など、ゲーム画面に重なっているものを消してください

ほかの症状は[うまく表示されないとき](docs/troubleshooting.md)を見てください。

## 通信と保存

- ジャケット画像と、設定したときは DJ CLASS・DJ POWER を V-Archive から取得します。パネルのフォントは Google Fonts から読み込みます
- プレイ記録（`play_records.csv`）とスクリーンショット（`screenshots/`）は、exe と同じフォルダに保存するだけで、どこにも送りません

送る内容と止め方は[通信する相手と、保存するもの](docs/reference.md#通信する相手と保存するもの)にあります。

## 詳しい説明

| 内容 | ファイル |
| --- | --- |
| 起動の方法と設定 | [docs/setup.md](docs/setup.md) |
| パネルの種類・大きさ・見た目の変更 | [docs/panels.md](docs/panels.md) |
| DJ CLASS と DJ POWER | [docs/djclass.md](docs/djclass.md) |
| NEW RECORD の判定・プレイ記録・累計・スクリーンショット | [docs/records.md](docs/records.md) |
| 曲名の表記・色・ジャケット画像の変更 | [docs/customize.md](docs/customize.md) |
| コマンドラインオプション・出力ファイル・URL の一覧 | [docs/reference.md](docs/reference.md) |
| うまく表示されないとき | [docs/troubleshooting.md](docs/troubleshooting.md) |
| 仕組み・ファイルの構成・exe のビルド（開発者向け） | [docs/development.md](docs/development.md) |

## 謝辞

- [Overmax](https://github.com/orphera/overmax)（楽曲の認識と IPC）
- [V-Archive](https://v-archive.net)（楽曲データ・ジャケット画像・DJ CLASS・DJ POWER。[Open API](https://github.com/djmax-in/openapi/wiki)）
- [DJMAX/TAPSONICシリーズ攻略wiki](https://w.atwiki.jp/djmaxinfo/)（`song_titles.json` の曲名の表記）

## ライセンス

[MIT License](LICENSE) です。exe に入っているライブラリには、それぞれのライセンスが適用されます（リリースの `LICENSES.txt`）。

DJMAX RESPECT V の名前・画像などの権利は、それぞれの権利者にあります。ゲームの画像は、このリポジトリと exe に入れていません。MAX COMBO / PERFECT PLAY のマークと収録DLC のバッジは、ゲームの表示に似せて描いたものです。
