# Kodi pydtcpip 0.4.1

Kodi 21.2 / Linux x86_64 / Python 3.13 向け。Kodi 標準 UPnP DMS を維持し、pydtcpip の SSDP 探索・Browse API で要求ごとに DLNA の一覧を取得する。独自の録画一覧キャッシュ・定期同期はない。機器は通知された friendlyName で表示し、録画を UDN と object ID で識別する。DTCP-IP の元形式リソースを持つ録画映像のみを公開する。

## 導入・更新

Kodi 標準 UPnP サーバーを有効にし、アドオンをインストールする。アドオンの `bind_ip` はサーバーの LAN IPv4 アドレス、`port` は HTTP ポート（既定 57080）。既存の設定と資格情報を引き継げる。旧 `advertised_host` は使用しない。サーバーとクライアントはその IPv4 アドレスに到達できる必要がある。

アドオンのサービスが Kodi の標準 `sources.xml` に次の共有対象を登録する。既存の他のソースは維持する。同じソースを繰り返し登録しない。変更が必要な場合のみ標準 `RestartApp` でサーバー側 Kodi を再起動する（Linux の標準 `kodi` ランチャーを利用する専用サーバーを想定）。主プロファイルを使用する。クライアント側でのソース登録・DNS 別名・advancedsettings.xml の追加設定は不要。UPnP の標準的な有効化・到達性・機器発見は別途必要であり、拠点間の IP 到達性だけで UPnP 機器の自動発見は保証されない。

- 動画ソース: `plugin://plugin.video.pydtcpip/`
- ファイルソース: `http://<bind_ip>:<port>/pydtcpip/`

## 再生

公開するリソースは機器が報告する復号後サイズと録画時間で決定する。

| 復号後サイズ | 録画時間 | 方式 |
| --- | --- | --- |
| 既知 | 既知 | TS（Kodi 標準 DMS 中継、正確な Content-Length） |
| 既知 | 不明 | TS（同上） |
| 不明 | 既知 | 1 セグメントの HLS VOD |
| 不明 | 不明 | FFmpeg 標準 HLS muxer による順次生成 |

有効な dlna:cleartextSize があれば、その正確なサイズを TS GET の Content-Length として通知する。暗号化 HTTP の res@size は代用しない。TS の HEAD は一覧表示時の項目ごとの再探索を避けるため、長さを返さない。

未知サイズで録画時間が既知なら従来の有限 HLS VOD を利用する。両方未知なら FFmpeg を使い、再生時間を実測した短い TS セグメントを順次生成し、FFmpeg が実際に生成したプレイリストを公開する。入力 EOF と muxer の正常終了後に ENDLIST を返す。どちらの HLS も Kodi 標準 DMS は小さなプレイリストを公開し、クライアントはその絶対 URL でセグメントを受信する。後者だけサーバーに FFmpeg が必要（Debian: `apt install ffmpeg`、ZIP ビルド時の検証にも FFmpeg が必要）。再エンコード・録画全体の事前保存・録画一覧の独自キャッシュ・サイズや全体時間の推定は行わない。順次生成では一時ディレクトリ内に rolling playlist と短い TS を保持し、再生完了・中断後のアイドル時やサービス終了時に削除する。任意位置シークや複数同時再生は提供しない。

正当に利用を許可された資格情報の `credentials.env` は、設定の `credentials_dir` が示すディレクトリに Kodi ユーザー所有・0600 で置く。再生要求時に読み込むため、ファイル配置のための再起動は不要。資格情報は ZIP に含めない。再生は pydtcpip による資格情報の読み込み・機器認証・受信が成功した場合に限られ、別の再生許可設定は不要。クライアントへの配信は通常の HTTP であり、DTCP-IP の出力保護は提供しない。許諾された用途と信頼済みネットワークに限定する。再生は順方向・同時1セッション。実テレビ・出力保護適合性、放送品質での実時間再生、Windows/Android TV および拠点間の動作は未検証。

## 再生診断

Kodi のサービスを systemd で起動する場合、`journalctl -u kodi.service -f` で共有ソースの登録、再生要求・HTTP 拒否理由・録画情報取得（通知する復号後サイズまたは unknown）・資格情報検証・pydtcpip の認証/受信イベント・最初のデータ・送信バイト数・キャンセル・例外の型と発生箇所を確認できる。例外文、スタックのローカル変数、証明書、秘密鍵、URL、録画名、イベントのデータ本体はアドオンの診断ログに出力しない。Kodi 本体のログは別途扱う。設定変更やデバッグモードは不要。

## 配布 ZIP の生成

対象の Linux x86_64 / CPython 3.13 と pip を使用する（pydtcpip の固定コミット取得には git が必要）。リポジトリルートで実行:

```sh
python3.13 plugin.video.pydtcpip/tools/build_zip.py --output-dir dist
```

`requirements.txt` の依存を `resources/lib` に導入し、Kodi 用ディレクトリを標準ライブラリ zipfile で直接 ZIP 化する。バージョンは addon.xml で管理する。アドオン自身の setuptools / wheel ビルドは不要。

公開成果物は 0.3.4 の検証済み依存バンドルと同一の依存を使う。再現時は 0.3.4 の配布 ZIP を指定できる（SHA-256 と ABI を検証し、resources/lib のみを取得）。

```sh
python3.13 plugin.video.pydtcpip/tools/build_zip.py --output-dir dist \
    --dependency-zip /path/to/plugin.video.pydtcpip-0.3.4-linux-x86_64-cp313.zip
```

ビルダーは展開した ZIP の依存読み込み、HTTP サービスの起動・終了、4 通りの配信分岐・HLS の正常終了と送信内容、標準共有ソースの登録を検証する。VM 固有設定・資格情報・生成物は Git に含めない。
