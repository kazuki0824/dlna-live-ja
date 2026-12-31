# Kodi pydtcpip 0.3.5

Kodi 21.2 / Debian 13 / Python 3.13 x86_64 向け。標準 DMS を維持し、pydtcpip の既存 SSDP 検出と Browse API で要求ごとに元の DLNA 一覧を読み込む。独自の録画一覧 DB・キャッシュ・定期同期はない。Kodi 自身のキャッシュは従来通り。

## 導入（既に Kodi DMS が稼働している VM）

0.3.3 導入済み環境は Kodi 停止中に ZIP を差し替え、既存の標準動画ソース名のみ変更する。設定・資格情報・他の動画ソースは保持する。
`tools/provision.py` は既存 EDCB ソース等を保持し、登録済みの本拡張機能用ソースだけを更新する。Kodi が動作中に sources.xml を編集してもメモリ上の設定へ反映される保証がないため、停止中に実行する。Kodi の通常 ZIP インストールだけで標準ソースまで即時登録する API は確認できていない。

0.3.4 からの更新は Kodi 停止中にアドオンディレクトリを差し替えて再起動するだけでよい。0.3.3 から更新する場合のみ、既存ソース名を同梱の `tools.provision.rename_existing_source(profile)` で更新できる。VM 固有の更新スクリプトやビルドキットは配布しない。

既存の公開ホスト設定をそのまま使用する。神戸・横浜のクライアントと Kodi VM 自身から Kodi VM に解決できる DNS 別名が必要。Kodi 21.2 が自分の IP をローカルとして扱い、未知長ストリームの標準プロキシが 0 バイトを返す既知制約があるため。マルチキャスト DNS の拠点間到達は前提にしない。クライアント個別 IP の入力は不要。サービスを起動する前に TCP 57080 と DMS を信頼済み LAN / Tailscale 経路に限定し、公開インターネットに開放しない。

Kodi を起動した後、利用者の正当に利用許可された credentials.env を `/var/lib/kodi/pydtcpip-credentials/credentials.env` に Kodi ユーザー所有、0600 で配置する。フォルダは導入時に生成される。資格情報は ZIP に含めない。再生要求時に読み込むので配置のための再起動は不要。出力許可設定 `output_authorized` は既定 false のまま保持し、出力条件が別途確認された場合にのみ有効化する。

## 自動検出・一覧

標準 DMS の Files に `DTCP-IP recordings` を公開する。既存 pydtcpip の SSDP 探索で見つかった MediaServer（自己を除く）を、機器が通知する friendlyName で表示する。機器の個別設定やメーカー名による選別は不要。機器内フォルダーを開くたびに pydtcpip の browse_all を実行し、DTCP-IP の元形式リソースを持つ録画映像を列挙する。通常の video/* MIME 判定ではなく録画クラスと保護リソースを利用する。複数ページも pydtcpip の既存実装で取得する。録画は機器 UDN と object ID の組で識別する。Kodi 本体のキャッシュ動作は変更しない。

旧版のクライアント IP 許可リストは廃止し、アクセス制御は既存ネットワーク境界へ移す。ストリームは順方向のみ、同時1セッション。Kodi / pydtcpip 本体の変更なし。実テレビ・Android TV・実 Tailscale 経路での動作は未検証。


## 配布 ZIP の生成

対象と同じ Linux x86_64 / CPython 3.13 環境で、リポジトリルートから実行する。ビルダーは requirements.txt の依存を pip で resources/lib に導入し、Kodi 用のディレクトリを Python 標準ライブラリ zipfile で直接 ZIP 化する。アドオン自身の setuptools / wheel ビルドは不要で、バージョンは addon.xml のみで管理する（pydtcpip の固定コミット取得には git が必要）。

```sh
python3.13 plugin.video.pydtcpip/tools/build_zip.py --output-dir dist
```

0.3.5 の公開アーティファクトは、検証済み 0.3.4 の依存バンドルを変更せず利用した。再現する場合は 0.3.4 の配布 ZIP を取得して指定する（ビルダーが SHA-256 と ABI を検証し、旧版からは resources/lib のみを取得する）。

```sh
python3.13 plugin.video.pydtcpip/tools/build_zip.py --output-dir dist \
    --dependency-zip /path/to/plugin.video.pydtcpip-0.3.4-linux-x86_64-cp313.zip
```

ビルダーは ZIP を展開して同梱依存の読み込みと HTTP サービスの起動・終了を検証する。VM 固有の設定、クレデンシャル、生成物は Git に含めない。
