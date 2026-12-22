![ぷちとも / PuchiTomo](app/assets/banner.jpeg)

# ぷちとも / PuchiTomo

Windowsのデスクトップで、好きなキャラクターと文字や声で会話できるアプリです。話しかけたときは表情を変えて返事をします。作業中は操作バーを隠して、キャラクターだけを机の隅に置いておけます。

**1.1.2** · Windows 10 / 11 x64 · 日本語 / English · [MIT（コード）](LICENSE) · [素材と音声の利用条件](app/ASSETS.md)

**[Windows 版をダウンロード / Download for Windows](https://github.com/kagekage4113-lab/puchitomo/releases/latest)**

「Assets」の `PuchiTomo-Setup-…-Windows-x64.exe` を実行してください。更新する場合は、先にぷちともを終了してください。

## できること

- **話す**　テキストチャット、マイクを使うLive、履歴の確認。返事の読み上げには日本語のVOICEVOX、英語のKokoroなどを選べます。
- **一緒に過ごす**　日本語と英語で各5種類の初期キャラクター。性格・話し方・声・大きさを変えられます。右クリックで操作バーを表示、非表示にできます。
- **自分で作る**　好きな立ち絵からキャラクターを作り、登録後も編集や削除ができます。[ぷちねこの作例と手順](app/SheetLab/使い方.md)
- **表情とポーズを組み合わせる**　ぷちねこに「怒りながら万歳して」と話しかけてみてください。追加のMotionシートで、自作キャラにも7ポーズを登録できます。「設定 → 人格」で表情と動作の頻度を個別に調整できます。[追加手順と外部描画](app/SheetLab/Motion.md)

**v1.1.2**　表示倍率の違うモニター間で、画面端へドラッグしたときの表示崩れを改善しました。Geminiの生成用プロンプトを更新し、立ち絵が上段からはみ出して表情が下にずれたシートも、3段の境界を判別できる場合は自動で補正します。「口・通常 が空です」と出た方は、元のPNGをもう一度「キャラクター作成」で開いてください。

**v1.1.1**　長髪のキャラで目や口があごの下にずれる場合は「ポーズを追加」の「顎の位置 Y」を調整できます。尻尾が二重になるときは「通常の背面装飾を隠す」をオンにしてください。

## ソースから起動する

Python 3.12（64ビット）を用意します。GitHubの **Code → Download ZIP** で取得して展開し、READMEがあるフォルダーでPowerShellを開きます。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

2回目からは最後の行だけで起動できます。キャラクター作成だけ試す場合は最後に `--creator` を付けます。会話用のログインは不要です。

1. 初回の「接続ガイド」でキャラクターを選びます。会話にはCodex CLIとChatGPTアカウントを使います。ChatGPTデスクトップアプリは不要です。
2. 日本語の声を使うときは [VOICEVOX](https://voicevox.hiroshiba.jp/) を別途導入します。VOICEVOXを起動してから、接続ガイドの「起動・接続確認」を押します。接続先と話者数が出たら読み上げを有効にして保存します。
3. キャラクターを右クリックすると、設定と接続ガイドを再び開けます。「設定 → 音声出力」で声を試聴できます。英語への切り替えは「設定 → 一般」です。

詳しい手順は起動後の「使い方を見る」、または手元の `app/Guide.html` にあります。[開発・テスト・ビルド](BUILD.md)

## データとプライバシー

文字入力やLiveの開始時にCodexの接続と利用枠を確認します。送信前の入力欄の文章はCodexに渡しません。

会話時は入力した内容、人格設定、文脈などをCodex CLI経由で送信します。アカウントの利用枠を消費します。Liveとマイクテストではブラウザーが音声認識のために音声を外部に送る場合があります。操作バーを隠してもLiveは継続します。終了するときは右クリックから停止してください。

ソースから `run.py` で起動した場合、設定、キャラクター、会話履歴は `.local/app/` に保存されます。個人情報を含むことがあります。ログやフォルダー全体を公開しないでください。

## ライセンスとクレジット

自作コードの改変、再配布、商用利用を歓迎します。[MITライセンス](LICENSE)の著作権表示と許諾文を残してください。キャラクター、画像、音声、外部ライブラリは[別の条件](app/ASSETS.md)で提供されます。非公式の二次創作と生成AIを利用した画像を含みます。

初期音声　VOICEVOX:ずんだもん / VOICEVOX:四国めたん / VOICEVOX:春日部つむぎ / VOICEVOX:雨晴はう

## English

Quit PuchiTomo before updating. Download the Windows x64 setup EXE from [Releases](https://github.com/kagekage4113-lab/puchitomo/releases/latest). Try asking Puchineko to “raise both hands with an angry face.” You can adjust expression and gesture frequency independently, edit saved characters, and add [optional poses](app/SheetLab/Motion.md) to your own artwork.

**v1.1.2** Dragging to the edge of a display is more reliable across monitors with different scaling. We updated the Gemini prompts. If oversized figures pushed the expressions down, SheetLab can now realign clearly separated rows on import. Reopen the original PNG to try it.

**v1.1.1** In Add poses, adjust Chin Y if the face is too low on a long-haired character. Enable Hide neutral rear layer if the body already includes a tail.

Typing or starting Live triggers a Codex connection and usage check. Text drafts stay on your device until you send them.

PuchiTomo is a Windows desktop companion with chat, voice replies, expressive characters and a character editor. Use the PowerShell commands above with 64-bit Python 3.12. Run `run.py --creator` to try the editor independently. For chat, follow Connection setup to sign in through Codex CLI. Choose English in Settings → General and download the optional Kokoro voices under Voice output. Open `app/Guide-en.html` locally for details.

Chat sends messages and context to the connected service. Browser speech recognition may transmit audio. Keep your local data private. Original code is [MIT licensed](LICENSE). [Artwork, character and voice terms](app/ASSETS.md) apply separately.

不具合の報告や改善案は [Issues](https://github.com/kagekage4113-lab/puchitomo/issues) へ。バージョン、操作手順、実際に起きたことを添えてください。
