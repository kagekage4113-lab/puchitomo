# 追加ポーズ / Motion

通常シートだけでキャラクターは完成します。ポーズを使いたいときだけ、追加シートを1枚取り込んでください。

## ぷちねこで試す

同梱のぷちねこには通常姿勢と追加7ポーズが入っています。「設定」→「キャラクター」でぷちねこに切り替え、右クリックの「ポーズ」から選べます。登録は不要です。

### サンプルを編集して別キャラとして保存する場合

1. キャラクター作成で案内を閉じ、シートを開く前に右側の「Motion サンプルを開く」を押します。
2. 「万歳」と「哀」などを組み合わせて「動作テスト」をオンにします。ここでの表情・反転・動作テストは確認用です。
3. 「適用」で戻り、名前を付けて保存・登録します。設定 → キャラクターで新しい名前を選んで切り替えます。
4. キャラクターか通知領域のアイコンを右クリックし「ポーズ」を選びます。「通常」は元の姿勢です。つまんでいる間は専用の絵に切り替わります。起動時とキャラクターの読み直し時は通常に戻ります。

## 会話からポーズを指定する

Motionを登録したキャラに、チャットやLiveで「怒りながら万歳」「指をさして」「笑顔で腕組みして」と頼めます。利用できるポーズは右クリックの「ポーズ」で確認できます。この項目がない場合は、追加シートを登録し、使うポーズを有効にしてください。

「設定」→「人格」で表情と動作の頻度を別々に選べます。会話の中で自発的に表現する頻度の目安です。動作が「小」でも「万歳して」などのリクエストには応じられます。追加ポーズのないキャラでも表情の頻度を設定できます。

返答の表情とポーズは吹き出しが消えるまで続きます。右クリックで選んだポーズがあれば、その姿勢に戻ります。返答中に手動でポーズを切り替えた場合は手動の選択を優先します。

Characters with Motion enabled can respond to requests such as “angrily raise both hands” or “point your finger” in chat and Live. Right-click → Pose shows available gestures. A conversational gesture is temporary. Manual selections take precedence.

## 自分のキャラクターに追加する

通常シートを開いて「ポーズを追加」→「生成プロンプトをコピー」。Geminiに通常シートを添付して貼り付けます。フルサイズの透過PNGをポーズ画面にドロップします。単色の緑・青・マゼンタ背景も利用できます。

| 左から | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| 上段 | 表情なしの頭だけ | 説明 | 指差し | 考える |
| 下段 | 万歳 | 驚き | 落胆 | 腕組み |

- 推奨サイズは2816×1408です。頭以外の7マスはすべて首から靴底までを描きます。
- 自動で合わせた後、首の位置・傾き、頭や体の大きさ、顔のパーツの位置をポーズごとに調整します。位置は1マス704換算です。頭の基準は顎、体は足元を固定します。手は頭の後ろに描画されます。
- 不要な姿勢は「このポーズを使う」をオフにします。全部外すときは「シートを外す」。変更後は「適用」で戻り、通常シートと一緒に保存します。作成画面で Ctrl+Z で元に戻せます。
- 追加データは保存したPNGの専用領域に入ります。元ファイルを保管してください。編集ソフトで再保存すると配置やポーズの情報が消える場合があります。

## 外部描画 / Offline rendering

次の例をアプリフォルダーの scene.json に保存した場合、下のコマンドで開始から1.5秒時点の透過PNGを1枚作れます。会話、音声合成、動画編集、サーバー起動は行いません。信頼できるローカルファイルを使用してください。

```json
{
  "width": 1280, "height": 720,
  "characters": {"openeko": "assets/motion-example.png"},
  "events": [
    {"character": "openeko", "start_ms": 1200, "duration_ms": 2500,
     "emotion": "angry", "motion": "point", "facing": "right",
     "x": 40, "y": 40, "size": 640, "blink": "auto"}
  ]
}
```

```powershell
.\runtime\python.exe -B render_scene.py scene.json 1500 frame.png
```

Use a new PNG output path. In a source checkout use your Python environment and app/render_scene.py. For multiple frames create a QApplication and reuse render_scene.Scene(path).render(ms), which returns a transparent QImage. All inputs are local. Relative paths resolve from the scene file.

- Each event draws one character during [start_ms, start_ms + duration_ms). Later events draw on top. Use adjacent non-overlapping events to switch poses. Multiple characters can share a sheet.
- x and y set the top-left of the square in pixels. size sets its width and height. facing accepts original, mirror, left or right. A front-facing sheet uses left for its original image.
- emotion accepts natural, joy, angry, sad, surprise or sleepy. motion accepts natural, explain, point, think, celebrate, shock, disappointed or arms_crossed. Only natural is available without a Motion attachment.
- Add `"audio": "dialogue_001.wav"` to an event for automatic lip sync from a PCM WAV starting at the event’s first millisecond. blink accepts "auto", true (eyes closed) or false. The renderer does not play or encode audio.
