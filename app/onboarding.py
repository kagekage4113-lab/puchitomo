"""First-run & repair dialog. No model turn is sent here."""
from language import EN,tr
from pathlib import Path
import os
import threading
import subprocess
import sys
from PySide6.QtCore import Qt,QUrl,Signal,QTimer
from PySide6.QtGui import QDesktopServices,QPixmap,QColor
from PySide6.QtWidgets import (QDialog,QLabel,QHBoxLayout,QVBoxLayout,QPushButton,
    QFrame,QCheckBox,QFileDialog,QMessageBox,QComboBox,QScrollArea,QWidget)
import connections as con
from character_assets import list_presets,CharacterArt,activate,snapshot
from apets_bench.core import write_json

def open_url(link):
    QDesktopServices.openUrl(QUrl(link))

def launch_sheetlab():
    subprocess.Popen([sys.executable,'-B','-E','-s','-X','utf8',
                      str(con.ROOT/'SheetLab/sheetlab.py')],cwd=con.ROOT/'SheetLab')

def choose_path(parent,key):
    labels={'voicevox':('VOICEVOX.exe','run.exe'),'softalk':('SofTalk.exe',)}
    names=labels[key]
    start=''
    name,_=QFileDialog.getOpenFileName(parent,tr('実行ファイルの場所を指定','Locate program'),start,
                                        tr('対応するファイル (','Supported files (')+' '.join(names)+')')
    if not name:return False
    if Path(name).name.casefold() not in [n.lower() for n in names] or not con.available(Path(name)):
        QMessageBox.warning(parent,tr('指定できません','Invalid choice'),tr('正しい実行ファイルを選択してください。','Select the correct executable.'))
        return False
    con.remember(**{key:name})
    return True

class Guide(QDialog):
    completed=Signal(str,bool,str,str)
    def __init__(self,config_path,cfg,parent=None):
        super().__init__(parent)
        self.path=config_path; self.cfg=cfg; self.pending=False; self.first=parent is None
        self.setWindowTitle(tr('ぷちとも  /  接続ガイド','PuchiTomo  /  Connection setup'))
        self.resize(min(790 if EN else 710,self.screen().availableGeometry().width()-40),min(780,self.screen().availableGeometry().height()-70))
        self.setMinimumSize(520,430)
        self.setStyleSheet("""
            QDialog, QScrollArea, QWidget#body { background:#f3f6f9; border:0; }
            QWidget { color:#253451; font:10pt "Yu Gothic UI"; }
            QLabel#heading {font-size:17pt;font-weight:700;}
            QFrame#card {background:white;border:1px solid #dce3eb;border-radius:12px;}
            QLabel#title {font-size:12pt;font-weight:700;color:#164b55;}
            QLabel#hint {color:#506481;}
            QPushButton,QComboBox { background:#fff;border:1px solid #b8c8d4;padding:7px 10px;border-radius:6px; }
            QPushButton:hover {background:#e9faf4;border-color:#248576;}
            QPushButton#go {background:#12675e;color:white;font-weight:bold;padding:9px 18px;}
            QPushButton:disabled {color:#8597a8;background:#e6ebef;}
            QCheckBox {spacing:7px;}
        """)
        layout=QVBoxLayout(self); layout.setContentsMargins(20,18,20,18)
        title=QLabel(tr('ぷちともをはじめる','Welcome to PuchiTomo') if self.first else tr('接続ガイド','Connection setup'));title.setObjectName('heading')
        layout.addWidget(title)
        layout.addWidget(QLabel(tr('設定はあとからキャラクターを右クリックして変更できます。','Right-click your character to change settings later.')))
        sc=QScrollArea();sc.setWidgetResizable(True);layout.addWidget(sc,1)
        body=QWidget();body.setObjectName('body');sc.setWidget(body)
        content=QVBoxLayout(body);content.setContentsMargins(0,8,6,8);content.setSpacing(10)
        self.actions=[]
        def card(title,info):
            box=QFrame();box.setObjectName('card');content.addWidget(box)
            v=QVBoxLayout(box);v.setContentsMargins(16,12,16,12)
            head=QLabel(title);head.setObjectName('title');v.addWidget(head)
            lab=QLabel(info);lab.setWordWrap(True);lab.setObjectName('hint');v.addWidget(lab)
            return v
        def row(v,*items):
            h=QHBoxLayout();v.addLayout(h)
            for label,func in items:
                b=QPushButton(label);b.setAutoDefault(False);b.clicked.connect(lambda _,f=func:f())
                h.addWidget(b);self.actions.append(b)
            h.addStretch()
        def status(v,text):
            label=QLabel(text);label.setTextFormat(Qt.TextFormat.PlainText);label.setWordWrap(True);v.addWidget(label)
            return label
        if self.first:
            v=card(tr('一緒に過ごすキャラクター','Choose a character'),tr('声と会話履歴はキャラクターごとに分かれます。','Each character has its own voice and chat history.'))
            self.presets=list_presets(self.path.parent); self.pick=QComboBox()
            for pid,item in self.presets.items():self.pick.addItem(item['name'],pid)
            self.pick.setCurrentIndex(max(0,self.pick.findData(cfg['active_character'])))
            h=QHBoxLayout();v.addLayout(h);self.avatar=QLabel();self.avatar.setFixedSize(84,84)
            h.addWidget(self.avatar);h.addWidget(self.pick,1)
            self.pick.currentIndexChanged.connect(self.preview);self.preview()
            create=QLabel(tr('好きな立ち絵からも作れます。起動後に右クリック → キャラクター作成。','Use your own artwork, too. Right-click → Create character after setup.'))
            create.setWordWrap(True)
            create.setObjectName('hint')
            v.addWidget(create)
            self.creator_help=QPushButton(tr('ぷちねこの作り方を見る','See how to make Puchineko'))
            self.creator_help.setAutoDefault(False)
            self.creator_help.clicked.connect(lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(con.ROOT/tr('Guide-creator.html','Guide-creator-en.html')))))
            v.addWidget(self.creator_help,0,Qt.AlignmentFlag.AlignLeft)
        v=card(tr('01   ChatGPTで会話する','01   Connect to ChatGPT'),tr(
            'ChatGPTアプリは不要です。会話にはChatGPTアカウントと、接続用の「Codex CLI」が必要です。設定済みなら「接続確認」だけで確認できます。',
            'No ChatGPT desktop app needed. Chat requires a ChatGPT account and Codex CLI. Already set up? Select Check connection.'))
        row(v,(tr('接続確認','Check connection'),lambda:self.task('cli',con.check_chat)),
            (tr('診断ログ','Diagnostics'),self.open_log))
        self.check_btn,self.log_btn=self.actions[-2:]
        self.check_btn.setObjectName('go')
        error=con.links().get('cli_setup_error')
        self.cli=status(v,error or tr('ログイン状態と利用枠を確認します。会話文は送信しません。','Checks sign-in and usage limits without sending a chat message.'))
        self.log_btn.setVisible(bool(error) and (con.ROOT/'cli-install.log').is_file())
        def step(name,callback,explanation):
            h=QHBoxLayout(); v.addLayout(h)
            b=QPushButton(name);b.setAutoDefault(False);b.setFixedWidth(max(212,b.sizeHint().width()))
            b.clicked.connect(lambda checked=False: callback())
            hint=QLabel(explanation);hint.setWordWrap(True);hint.setObjectName('hint')
            h.addWidget(b);h.addWidget(hint,1);self.actions.append(b)
            return b
        self.account_btn=step(tr('1　アカウント作成','1   Sign up'),lambda:open_url('https://chatgpt.com/'),
            tr('初めての方は公式サイトで「新規登録」を選びます。登録済みの方は次へ。','Choose Sign up on the official site. Skip if you already have an account.'))
        self.install_btn=step(tr('2　Codex CLIを導入','2   Install CLI'),self.install,
            tr('未導入の場合のみ、確認後にWindowsのWinGetで追加します。','If missing, install with WinGet after confirmation.'))
        self.login_btn=step(tr('3　ChatGPTでログイン','3   Sign in'),
            lambda:self.task('cli',lambda:con.check_chat(True),tr('ブラウザで認証してください。','Sign in using your browser.')),
            tr('ブラウザでCodexへの接続を許可します。戻ると自動で接続を確認します。','Sign in with ChatGPT in your browser. We will check the connection automatically.'))
        v=card(tr('02   VOICEVOXで返事を読み上げる（推奨）','02   Voice replies with Kokoro'),tr(
            '日本語の標準音声にはVOICEVOXが必要です。無料のWindows版を公式サイトから入れて一度起動し、「起動・接続確認」を押してください。文字だけでも会話できます。',
            'Download Kokoro once for English speech on this PC. You can also chat using text only.'))
        if not EN:row(v,(tr('公式からダウンロード','Download VOICEVOX'),lambda:open_url('https://voicevox.hiroshiba.jp/')),
            (tr('VOICEVOXの場所','Locate VOICEVOX'),lambda:self.browse('voicevox')),(tr('起動・接続確認','Start and check'),lambda:self.task('vv',self.check_vv,tr('話者一覧を確認中です…','Checking voices…'))))
        if not EN:self.actions[-3].setObjectName('go')
        self.vv=status(v,tr('起動済みならそのまま接続します。音声なしでも文字で会話できます。','You can always chat without speech.'))
        self.vv.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.auto=QCheckBox(tr('ぷちとも起動時にVOICEVOXのエンジンを裏で起動する','Start VOICEVOX in the background when PuchiTomo opens'))
        self.auto.setChecked(con.links().get('autostart',False));v.addWidget(self.auto)
        self.auto.setVisible(not EN)
        self.vv.setVisible(not EN)
        if EN:
            import kokoro_tts as ko
            self.vv.setVisible(True)
            self.vv.setText('Kokoro ready.' if ko.installed() else 'Text chat works without installing voices.')
            if not ko.installed():
                def install_speech():
                    ko.install(lambda msg:None)
                    return 'Kokoro ready. Select a voice under Settings → Voice output.'
                row(v,('Get Kokoro (148 MB)',lambda:self.task('vv',install_speech,'Downloading from GitHub and PyPI…')))
        self.speak=QCheckBox(tr('チャット・Liveの返事を読み上げる','Read replies aloud'))
        self.speak.setChecked(cfg.get('chat_tts',False) and cfg.get('live_tts',False))
        if cfg.get('chat_tts',False)!=cfg.get('live_tts',False):
            self.speak.setTristate(True);self.speak.setCheckState(Qt.CheckState.PartiallyChecked)
        v.addWidget(self.speak)
        self.speech_changed=False
        self.speak.clicked.connect(self.speech_edited)
        self.auto_changed=False
        self.auto.clicked.connect(self.auto_edited)
        if EN and not ko.installed():self.speak.setChecked(False);self.speak.setEnabled(False)
        content.addStretch()
        foot=QHBoxLayout();layout.addLayout(foot)
        help_btn=QPushButton(tr('使い方を見る','User guide'));help_btn.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(con.ROOT/tr('Guide.html','Guide-en.html')))))
        foot.addWidget(help_btn)
        legal=QPushButton(tr('規約・クレジット','Terms & credits'))
        legal.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(con.ROOT/'legal'/tr('ja.html','en.html')))))
        foot.addWidget(legal);foot.addStretch()
        self.go=QPushButton(tr('このキャラで始める','Get started') if self.first else tr('保存して閉じる','Save and close'))
        self.go.setObjectName('go');self.go.clicked.connect(self.finish);foot.addWidget(self.go)
        self.completed.connect(self.result_ready)

    def speech_edited(self):
        self.speech_changed=True

    def auto_edited(self):
        self.auto_changed=True

    def preview(self):
        item=self.presets[self.pick.currentData()]
        art=CharacterArt(self.path.parent,item['config'])
        self.avatar.setPixmap(art.frames['natural'].scaled(84,84,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        if not EN and hasattr(self,'vv'):self.vv.setText(tr('選んだキャラの声は「起動・接続確認」で確認できます。','Check voices in Settings → Voice output.'))

    def open_log(self):
        log=con.ROOT/'cli-install.log'
        if log.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(log)))
        else:
            QMessageBox.information(self,tr('診断ログ','Diagnostics'),tr('この版で導入に失敗した場合、ここで最後のWinGet出力を確認できます。','WinGet output appears here if installation failed.'))

    def install(self):
        if QMessageBox.question(self,tr('Codex CLI の導入','Install Codex CLI'),tr('Windows のパッケージ管理機能（winget）で OpenAI.Codex をこのユーザーにインストールしますか？','Install OpenAI.Codex with Windows Package Manager (WinGet)?'))==QMessageBox.StandardButton.Yes:
            def install_and_check():
                con.install_cli()
                con.remember(cli_setup_error='')
                return con.check_chat()
            self.task('cli',install_and_check,tr('Codex CLI を導入して接続を確認しています…','Installing and checking Codex CLI…'))

    def browse(self,key):
        if choose_path(self,key):self.vv.setText(tr('保存しました。「起動・接続確認」を押してください。','Saved. Select Start and check.'))

    def check_vv(self):
        voice=self.check_cfg
        cfg=voice if voice.get('engine') in ('local','voicevox') else None
        base,styles=con.connect_voicevox(cfg)
        count=len({style['uuid'] or style['name'] for style in styles})
        status=tr(f'接続済み　{base}　話者{count}人　',f'Connected · {base} · {count} speakers · ')
        if voice.get('engine')!='aquestalk':
            label=voice.get('style_label','')
            if label and not any(v['label']==label for v in styles):
                raise RuntimeError(status+label+tr(' がありません。設定 → 音声出力で別の声を選んでください。',' is unavailable. Select another voice.'))
            return status+label+tr('　・　試聴は「設定 → 音声出力」から',' · Preview in Settings → Voice output')
        return status+tr('現在の声はSofTalkです。','Current voice uses SofTalk.')

    def task(self,key,fn,busy=tr('接続を確認しています…','Checking connection…')):
        if self.pending:return
        self.pending=True
        self.check_cfg=(self.presets[self.pick.currentData()]['config'] if self.first else self.cfg)['tts']
        if self.first:self.pick.setEnabled(False)
        for b in self.actions:b.setEnabled(False)
        self.go.setEnabled(False)
        label=getattr(self,key);label.setText(busy);label.setStyleSheet('')
        def work():
            action=''
            try:ok,msg=True,fn()
            except con.MissingCLI as exc:ok,msg,action=False,str(exc),'install'
            except con.SignInRequired as exc:ok,msg,action=False,str(exc),'login'
            except subprocess.TimeoutExpired:ok,msg=False,tr('時間内に確認できませんでした。もう一度お試しください。','Timed out. Please try again.')
            except Exception as exc:ok,msg=False,str(exc)[:180]
            try:self.completed.emit(key,ok,msg,action)
            except RuntimeError:pass
        threading.Thread(target=work,daemon=True).start()

    def result_ready(self,key,ok,msg,action=''):
        self.pending=False
        if self.first:self.pick.setEnabled(True)
        for b in self.actions:b.setEnabled(True)
        self.go.setEnabled(True)
        label=getattr(self,key);label.setText(msg);label.setStyleSheet('color:'+('#106a56' if ok else '#a33d27'))
        if key=='cli':
            if not ok and action=='install':
                label.setText(tr('Codex CLIが見つかりません。下の「2　Codex CLIを導入」から追加してください。','Codex CLI not found. Select Install CLI below.'))
            if not ok and action=='login':
                label.setText(tr('CLIの準備ができました。「3　ChatGPTでログイン」へ進んでください。','CLI ready. Select Sign in below.'))
            if action in ('login','install'):
                (self.login_btn if action=='login' else self.install_btn).setFocus()
            self.log_btn.setVisible(not ok and not action and (con.ROOT/'cli-install.log').is_file())
            if (ok or action=='login') and con.links().get('cli_setup_error'):
                con.remember(cli_setup_error='')
        if key=='vv' and ok:
            self.speak.setEnabled(True)
            if not self.speech_changed and not self.cfg.get('chat_tts') and not self.cfg.get('live_tts'):
                self.speak.setChecked(True)
                self.speech_changed=True
            if not EN and not self.auto_changed and (self.first or 'autostart' not in con.links()):
                self.auto.setChecked(True)

    def finish(self):
        if self.pending:return
        try:
            if self.first:
                changed=activate(self.cfg,self.presets[self.pick.currentData()])
                if EN:changed['tts']['engine']='kokoro'
                changed['language']='en' if EN else 'ja'
            else:
                changed=con.read_json(self.path)
            if (self.first or self.speech_changed) and self.speak.checkState()!=Qt.CheckState.PartiallyChecked:
                changed.update(chat_tts=self.speak.isChecked(),live_tts=self.speak.isChecked())
            if self.first or self.speech_changed:
                write_json(self.path,changed)
                if not self.first:self.cfg.update(chat_tts=changed['chat_tts'],live_tts=changed['live_tts'])
            con.remember(guided=True,autostart=self.auto.isChecked())
        except OSError:
            QMessageBox.warning(self,tr('保存できません','Cannot save'),tr('書き込みできるフォルダーにインストールしてください。','Install PuchiTomo in a writable folder.'));return
        self.accept()
