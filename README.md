![ぷちとも / PuchiTomo](app/assets/banner.jpeg)

# ぷちとも / PuchiTomo

Windowsのデスクトップで、好きなキャラクターと文字や声で会話できるアプリです。話しかけたときは表情を変えて返事をします。作業中は操作バーを隠して、キャラクターだけを机の隅に置いておけます。

**1.0.0** · Windows 10 / 11 x64 · 日本語 / English · [MIT（コード）](LICENSE) · [素材と音声の利用条件](app/ASSETS.md)

## できること

- **話す**　テキストチャット、マイクを使うLive、履歴の確認。返事の読み上げには日本語のVOICEVOX、英語のKokoroなどを選べます。
- **一緒に過ごす**　日本語と英語で各5種類の初期キャラクター。性格・話し方・声・大きさを変えられます。右クリックで操作バーを表示、非表示にできます。
- **自分で作る**　画像から目・口・眉の位置を調整して表情を作成。拡大や元絵の重ね合わせを使えます。[キャラクター作成ガイド](app/SheetLab/使い方.md)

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

会話時は入力した内容、人格設定、文脈などをCodex CLI経由で送信します。アカウントの利用枠を消費します。Liveとマイクテストではブラウザーが音声認識のために音声を外部に送る場合があります。操作バーを隠してもLiveは継続します。終了するときは右クリックから停止してください。

ソースから `run.py` で起動した場合、設定、キャラクター、会話履歴は `.local/app/` に保存されます。個人情報を含むことがあります。ログやフォルダー全体を公開しないでください。

## ライセンスとクレジット

自作コードの改変、再配布、商用利用を歓迎します。[MITライセンス](LICENSE)の著作権表示と許諾文を残してください。キャラクター、画像、音声、外部ライブラリは[別の条件](app/ASSETS.md)で提供されます。非公式の二次創作と生成AIを利用した画像を含みます。

初期音声　VOICEVOX:ずんだもん / VOICEVOX:四国めたん / VOICEVOX:春日部つむぎ / VOICEVOX:雨晴はう

## English

PuchiTomo is a Windows desktop companion with chat, voice replies, expressive characters and a character editor. Use the PowerShell commands above with 64-bit Python 3.12. Run `run.py --creator` to try the editor independently. For chat, follow Connection setup to sign in through Codex CLI. Choose English in Settings → General and download the optional Kokoro voices under Voice output. Open `app/Guide-en.html` locally for details.

Chat sends messages and context to the connected service. Browser speech recognition may transmit audio. Keep your local data private. Original code is [MIT licensed](LICENSE). [Artwork, character and voice terms](app/ASSETS.md) apply separately.

不具合の報告や改善案は [Issues](https://github.com/kagekage4113-lab/puchitomo/issues) へ。バージョン、操作手順、実際に起きたことを添えてください。
