#ifndef RuntimeDir
#define RuntimeDir "runtime"
#endif
[Setup]
AppId=OmebuAILab.PuchiTomo.Preview
AppName=PuchiTomo
AppVersion=1.1.1
VersionInfoVersion=1.1.1.0
AppVerName=PuchiTomo 1.1.1
DefaultDirName={localappdata}\Programs\PuchiTomo
DefaultGroupName=PuchiTomo
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=yes
OutputDir=dist
OutputBaseFilename=PuchiTomo-Setup-v1.1.1-Windows-x64
AppPublisher=OmebuAILab
SetupIconFile=app\assets\PuchiTomo.ico
UninstallDisplayIcon={app}\assets\PuchiTomo.ico
Uninstallable=not TestExtract
CreateUninstallRegKey=not TestExtract
UsePreviousAppDir=yes
UsePreviousGroup=no
CloseApplications=no
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"; InfoBeforeFile: "app\legal\before-en.txt"
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"; InfoBeforeFile: "app\legal\before-ja.txt"
[CustomMessages]
english.shortname=PuchiTomo
japanese.shortname=ぷちとも
english.cli=Check Codex CLI and install via WinGet if missing
japanese.cli=会話用の Codex CLI を確認し、未導入なら WinGet でインストールする
english.guide=PuchiTomo Guide
japanese.guide=ぷちとも の使い方
english.legal=Terms, privacy and credits
japanese.legal=利用規約・プライバシー・クレジット
english.lang=en
japanese.lang=ja
english.page=Guide-en.html
japanese.page=Guide.html
english.creator=Character creator
japanese.creator=キャラクター作成
english.wait=Checking Codex CLI…
japanese.wait=会話用の Codex CLI を確認しています…
english.launch=Start PuchiTomo
japanese.launch=ぷちとも を起動して初期設定を行う
[Messages]
japanese.SelectTasksLabel2=日本語の標準音声には VOICEVOX が必要です。文字のみでも会話できます。%nぷちともをアンインストールしても Codex CLI と VOICEVOX は残ります。
english.SelectTasksLabel2=Choose any additional tasks. Uninstalling PuchiTomo leaves Codex CLI and VOICEVOX installed.
japanese.ConfirmUninstall=%1 をアンインストールしますか？%n%nCodex CLI と VOICEVOX は残ります。登録キャラクター、設定、会話履歴も保持します。
english.ConfirmUninstall=Uninstall %1?%n%nCodex CLI, VOICEVOX, characters, settings and chat history will be kept.
[Tasks]
Name: "voicevoxpage"; Description: "VOICEVOX の公式ダウンロードページをセットアップ後に開く（日本語の読み上げに推奨）"; Languages: japanese; Flags: unchecked; Check: OfferVoicevoxPage
Name: "codexcli"; Description: "{cm:cli}"; Flags: unchecked
[Files]
Source: "app\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "app\ASSETS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "app\legal\*"; DestDir: "{app}\legal"; Excludes: "Qt-base-BSD.txt,Qt-Exceptions.txt,OpenSSL.txt,LLVM.txt"; Flags: ignoreversion recursesubdirs
Source: "{#RuntimeDir}\*"; DestDir: "{app}\runtime"; Excludes: "__pycache__,*.pyc,*.log,opencv_videoio_ffmpeg*.dll,qpdf.dll,opengl32sw.dll,Qt6MultimediaQuick.dll"; Flags: ignoreversion recursesubdirs
Source: "app\*.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "app\*.html"; DestDir: "{app}"; Flags: ignoreversion
Source: "app\apets_bench\*.py"; DestDir: "{app}\apets_bench"; Flags: ignoreversion
Source: "app\assets\*"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "app\SheetLab\*"; DestDir: "{app}\SheetLab"; Excludes: "*.pyc,*.log"; Flags: ignoreversion
Source: "app\config.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "app\characters\*"; DestDir: "{app}\characters"; Flags: recursesubdirs onlyifdoesntexist uninsneveruninstall
[Icons]
Name: "{group}\{cm:legal}"; Filename: "{app}\legal\{cm:lang}.html"; Check: not TestExtract
Name: "{group}\{cm:shortname}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -E -s -X utf8 ""{app}\mascot.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\PuchiTomo.ico"; Check: not TestExtract
Name: "{userdesktop}\{cm:shortname}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -E -s -X utf8 ""{app}\mascot.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\PuchiTomo.ico"; Check: not TestExtract
Name: "{group}\{cm:creator}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -E -s -X utf8 ""{app}\SheetLab\sheetlab.py"""; WorkingDir: "{app}\SheetLab"; IconFilename: "{app}\assets\PuchiTomo.ico"; Check: not TestExtract
Name: "{group}\{cm:guide}"; Filename: "{app}\{cm:page}"; Check: not TestExtract
[Run]
Filename: "https://voicevox.hiroshiba.jp/"; Tasks: voicevoxpage; Languages: japanese; Flags: shellexec skipifsilent nowait; Check: not TestExtract
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -E -s -X utf8 ""{app}\prepare_cli.py"""; WorkingDir: "{app}"; StatusMsg: "{cm:wait}"; Flags: runhidden waituntilterminated skipifsilent; Tasks: codexcli; Check: not TestExtract
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -E -s -X utf8 ""{app}\mascot.py"""; WorkingDir: "{app}"; Description: "{cm:launch}"; Flags: postinstall skipifsilent nowait; Check: not TestExtract
[UninstallDelete]
Type: files; Name: "{app}\install-language.txt"
[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (ExpandConstant('{param:RCVERIFY|0}') <> '1') then
    SaveStringToFile(ExpandConstant('{app}\install-language.txt'), ActiveLanguage, False);
end;

function TestExtract: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RCVERIFY|0}') = '1');
end;

#include "VOICEVOX-option.iss"
