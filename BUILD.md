# 開発・テスト・配布

Windows x64、Python 3.12、PowerShell での手順です。起動に必要なライブラリは [README](README.md) の手順で仮想環境に導入してください。

## 動作確認

プロジェクトのルートで実行します。マイク連携のブラウザー側のテストには Node.js を使います。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
New-Item -ItemType Directory -Path review -Force | Out-Null
foreach ($test in 'check.py','boot.py','guide_test.py','motion_test.py','dialogue_test.py','library_test.py','voice_test.py','bridge_test.py') {
    .\.venv\Scripts\python.exe -B -X utf8 $test
    if ($LASTEXITCODE) { throw $test }
}
node mic.cjs
Remove-Item Env:QT_QPA_PLATFORM
```

表情の描画、起動、日英切り替え、ガイド、音声連携を確認します。VOICEVOXの通信テストはPC内の模擬サーバーを使います。配布前にはWindowsの実機でログイン、音声の試聴、Liveの開始・ミュート・停止、再起動後の設定を確認してください。

開発用の `run.py` は初回に `app/` を `.local/app/` にコピーします。2回目からはユーザーの設定とキャラクターを保護してソースを更新します。初期キャラクターの変更を確認する際は、既存のデータを退避し、新しい作業用コピーを使ってください。

## Windows用インストーラー

Inno Setup 6（日本語言語ファイルを含む）と、再配布用に準備した独立したWindows x64版CPython 3.12環境が必要です。リポジトリにPython実行環境や作成済みのインストーラーは含めていません。

1. ルート直下の `runtime/` に再配布用の `python.exe`、`pythonw.exe`、DLL群、標準ライブラリ、`Lib/site-packages/` を配置します。依存バージョンは requirements.txt を参照してください。個人の作業環境や認証情報は同梱しないでください。
2. 同梱するDLLとライブラリを確認します。`app/legal/` の各言語の告知・ライセンスと実際の配布内容を一致させます。対応する上流ソースとビルド情報を `dist/PuchiTomo-Library-Sources.zip` に用意します。取得先は `app/legal/ja.html` の「ソースの入手」にあります。
3. 初期状態のソースツリーで以下を実行します。別の場所の実行環境を使う場合、環境変数とISCCの定義の両方に同じ絶対パスを設定します。

```powershell
$env:PUCHITOMO_RUNTIME = (Resolve-Path .\runtime).Path
$env:QT_QPA_PLATFORM = "offscreen"
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" "/DRuntimeDir=$env:PUCHITOMO_RUNTIME" PuchiTomo.iss
if ($LASTEXITCODE) { throw "Installer build failed" }
.\.venv\Scripts\python.exe -B -X utf8 verify.py
if ($LASTEXITCODE) { throw "Verification failed" }
Remove-Item Env:QT_QPA_PLATFORM
```

`verify.py` は告知文書のローカルリンクを調べ、配布予定の実行環境を `review/test-runtime/` に展開してテストを実行します。実行環境の変更時は新しい作業用フォルダーを使ってください。出力先は `dist/` です。配布時はインストーラー、ライセンス集、対応するソースアーカイブ、SHA256SUMS.txt をまとめて提供してください。利用条件の確認は [素材と外部ソフトウェア](app/ASSETS.md) から始められます。
