# MESHNOTE の開発に参加する

## 不具合の報告

[Issues](https://github.com/hamikuma/MESHNOTE/issues) には次の情報を添えてください。

- Windows、MESHNOTE、Blender のバージョンと、配布版・ソース実行のどちらか
- 入力形式、操作手順、カスタマイズの設定、期待した結果と実際の結果
- 「サンプルで試す」でも再現するか

購入したモデルや未公開作品は添付せず、同梱サンプルか再配布できる最小限の合成データで説明してください。`analysis.json`、ログ、スクリーンショットには作品名、ボーン名、パスなどが含まれる場合があります。必要な箇所だけを抜き出し、個人情報を伏せてください。

セキュリティ上の問題は公開 Issue に詳細を載せず、GitHub の Security タブに「Report a vulnerability」があればそちらを使用してください。利用できない場合は詳細を伏せたまま、非公開の連絡先を管理者に確認してください。

## 変更の作成

本プロジェクトは MIT License を採用しています。ご自身で権利を持ち、同じ条件で公開できる変更を送ってください。第三者の素材やライブラリには元のライセンスが適用されます。

1. フォークして作業ブランチを作り、[README](README.md) の手順で Windows に開発環境を用意します。以下の作業ディレクトリは `MESHNOTE_app` です。
2. UI は `app/ui/qml`、画面と処理の連携は `app/controllers`、画像生成やファイル処理は `app/services`、Blender 側の解析は `blender_worker/analyze.py` にあります。表示文言は `app/i18n/ja.json` も確認してください。
3. 不具合修正では再現テストを追加します。実モデルの代わりに `scripts/make_fixtures.py` で生成するデータを使えます。生成先の `tests/fixtures/generated` はコミットしません。
4. 次のコマンドを実行し、Pull Request に目的、動作の変化、テスト結果、スキップされた項目を記載します。依存関係や素材の追加時は出典、再配布条件、[第三者表記](licenses/THIRD_PARTY.md) とビルドへの同梱も確認してください。

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
powershell -ExecutionPolicy Bypass -File .\build.ps1 -SkipTests
```

Blender がない環境では実ファイル解析などがスキップされます。検出されない場合は PowerShell で `$env:MESHNOTE_BLENDER` に `blender.exe` のフルパスを設定してから再実行します。記録済みの解析結果は `tests/fixtures/recorded/sample` にあります。更新が必要なときだけ、同梱サンプルから `scripts/record_sample.py` で再生成して差分を確認してください。

## 配布前の確認

- ビルド先の `..\release\MESHNOTE` は毎回置き換わります。必要な出力はビルド前に退避してください。
- ビルド後の起動テストに加えて、付属サンプルで透明版と白背景版を確認します。配布用のコピーには出力フォルダ、ログ、個人設定を含めません。
- `_internal/licenses` の文書を確認し、対応するソースのコミットとビルド環境のバージョンを記録します。配布はフォルダ単位です。
