# Third-party components / 同梱ソフトウェアとライセンス

MESHNOTE の配布物（PyInstaller one-folder ビルド）には以下が含まれます。

| Component | Version | License | Notes |
|---|---|---|---|
| Python | 3.12 | PSF License (`Python-LICENSE.txt`) | runtime |
| Qt 6 / PySide6 / Shiboken6 (PySide6-Essentials) | 6.10.x | **LGPL-3.0** (`LGPL-3.0.txt`, `GPL-3.0.txt`) | 動的リンク（DLLとして `_internal/PySide6` に同梱、改変なし） |
| Pillow | 11–13 | HPND ほか (`Pillow/`) | image composition |
| NumPy | 2.x | BSD-3-Clause ほか (`numpy/`) | geometry arrays |
| PyInstaller | 6.11+ | GPL-2.0-or-later + Bootloader Exception (`PyInstaller/`) | bootloader |
| Noto Sans CJK JP | 2.004 | SIL OFL 1.1 (`NotoSansCJK-OFL.txt`) | Japanese text in UI & images |
| Inter | 4.x | SIL OFL 1.1 (`Inter-OFL.txt`) | Latin UI & labels |
| Lora | 3.x | SIL OFL 1.1 (`Lora-OFL.txt`) | Editorial theme titles |

配布版では `_internal/licenses/` がこの表の基準です。Pillow・NumPy・PyInstaller の各ディレクトリには、ビルド時に使用したパッケージからライセンス文書をコピーします。ソースから開発する場合は仮想環境の `Lib/site-packages/*-*.dist-info/licenses/` も参照してください。

## LGPL (Qt / PySide6) について
- Qt と PySide6 は改変せず、共有ライブラリ（DLL / .pyd）として同梱しています。利用者は同梱の Qt/PySide6 を、互換性のある別ビルドに差し替えることができます（`_internal/PySide6/` 以下を置換）。
- Qt / PySide6 のソースコードは https://download.qt.io/official_releases/QtForPython/ および https://code.qt.io/ から入手できます。
- one-folder 配布を採用しているのは、LGPL の差し替え要件を満たしやすくするためでもあります（one-file 形式は採用しません）。

## Blender
Blender（GPL-2.0-or-later / GPL-3.0）は **MESHNOTE の配布物に同梱しません**。インストール済みの Blender を検出して使うか、ユーザーが明示的に「準備する」を押した場合に限り、Blender Foundation 公式サイトから無改変の公式ビルド（4.5.9 LTS）を取得し、固定した SHA-256 で検証して利用者のPCに展開します（ソースは https://download.blender.org/source/ で入手可能）。
VRM の読み込みにサードパーティのアドオンは使用していません（Blender 同梱の glTF インポーターと、MESHNOTE 自身の VRM 拡張パーサー）。利用者のPCにインストール済みの Blender を別プロセスとして起動し、`blender_worker/analyze.py` を実行させます。

## フォント
同梱フォントは SIL Open Font License 1.1 に従い、フォント単体での販売はしません。予約フォント名は変更していません（ファイル抽出のみで改変なし）。
