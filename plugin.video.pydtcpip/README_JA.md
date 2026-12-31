# Kodi pydtcpip

Kodi 21.2 / Linux x86_64 / Python 3.13 向け。標準 DMS を維持し、pydtcpip の SSDP 探索・Browse API で要求ごとに DLNA の一覧を取得する。独自の録画一覧キャッシュ・定期同期はない。機器は通知された friendlyName で表示し、録画を UDN と object ID で識別する。DTCP-IP の元形式リソースを持つ録画映像のみを公開する。

## 導入

Kodi の標準 UPnP サーバーを有効にし、アドオンをインストールする。標準動画ソースには次の2つの共有対象を登録する（既存の登録はそのまま利用できる）。

- DTCP-IP recordings: `plugin://plugin.video.pydtcpip/`
- HTTP リソースの共有範囲: `http://<公開用ホスト>:57080/pydtcpip/`

アドオン設定の `bind_ip` はサーバーの LAN IPv4 アドレス、`advertised_host` はサーバーとクライアントの双方から解決できる DNS 別名を指定する。Kodi 21.2 では自分の IP をローカル扱いし、未知長ストリームの標準プロキシが 0 バイトを返す制約があるため。ポートは設定の `port` と一致させる。アドオン設定でクライアント・テレビ個別 IP の指定は不要。ソース登録と設定を変更する場合は Kodi を再起動する。クライアントは DMS が返した URL を独自に選択するため、直接 URL が必ず選ばれるわけではない。拠点をまたぐ場合は mDNS の .local 名だけに依存せず、双方で解決・到達できる公開用ホスト名を使用する。

### Kodi クライアントの名前解決設定（必要な場合）

Kodi 21.2 の標準 DMS は直接 HTTP URL と標準プロキシ URL を公開し、クライアントが再生に使うリソースを選ぶ。公開用ホスト名から IPv6 アドレスが選ばれ、直接 URL の IPv4 HTTP リスナーに到達できない場合、Kodi クライアントの標準設定 `advancedsettings.xml` の `hosts` で公開用ホスト名を到達可能なサーバー IPv4 に対応付ける。例（192.0.2.10 は文書用の例示アドレス。実際の設定に合わせること）:

```xml
<advancedsettings>
  <hosts>
    <entry name="kodi-server.local">192.0.2.10</entry>
  </hosts>
</advancedsettings>
```

サーバー側の `advertised_host` とクライアント側の `entry name` は一致させる。既存の `advancedsettings.xml` がある場合は既存の設定を維持して `hosts` に項目を追加し、Kodi を再起動する。この設定は Kodi の名前解決に限られ、OS の名前解決・IPv6・ネットワーク構成を変更しない。各クライアントから指定先の IPv4 アドレスへの到達性と、標準 UPnP によるサーバーの検出は別途必要である。拠点間の IP 到達性だけで UPnP のデバイス検出は保証されない。

Kodi 21.2 の標準 DMS と標準クライアントによる、模擬 DMS・合成 MPEG-TS での直接 URL 選択と未知長映像の再生は 0.3.9 で確認済み。実テレビの録画および拠点間 UPnP の動作は未検証。0.3.10 はこの導入手順を文書化した版で、サーバー実装・依存パッケージは 0.3.9 から変更していない。

録画の取得時に機器が DLNA の復号後サイズ (dlna:cleartextSize) を報告していれば、その正確なサイズを GET の Content-Length として通知する。暗号化 HTTP の res@size は代用しない。報告がない場合は従来どおり未知長の順方向転送で、標準 DMS のプロキシ経由では再生できない場合がある。直接 URL が選択される必要がある。全録画の一時保存・独自キャッシュ・サイズ推定は行わない。HEAD は一覧表示時の項目ごとの再探索を避けるため、長さを返さない。

正当に利用を許可された資格情報の `credentials.env` は、設定の `credentials_dir` が示すディレクトリに Kodi ユーザー所有・0600 で置く。再生要求時に読み込むため、ファイル配置のための再起動は不要。資格情報は ZIP に含めない。再生は pydtcpip による資格情報の読み込み・機器認証・受信が成功した場合に限られ、別の再生許可設定は不要。クライアントへの配信は通常の HTTP であり、DTCP-IP の出力保護は提供しない。許諾された用途と信頼済みネットワークに限定する。再生は順方向・同時1セッション。実テレビ・出力保護適合性は未検証。

## 再生診断

Kodi のサービスを systemd で起動する場合、`journalctl -u kodi.service -f` で再生要求・HTTP 拒否理由・録画情報取得（通知する復号後サイズまたは unknown）・資格情報検証・pydtcpip の認証/受信イベント・最初のデータ・送信バイト数・キャンセル・例外の型と発生箇所を確認できる。例外文、スタックのローカル変数、証明書、秘密鍵、URL、録画名、イベントのデータ本体はアドオンの診断ログに出力しない。Kodi 本体のログは別途扱う。設定変更やデバッグモードは不要。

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

ビルダーは展開した ZIP の依存読み込みと HTTP サービスの起動・終了を検証する。VM 固有設定・資格情報・生成物は Git に含めない。
