[Code]
function OfferVoicevoxPage: Boolean;
begin
  Result := not WizardSilent and
    not FileExists(ExpandConstant('{localappdata}\Programs\VOICEVOX\vv-engine\run.exe')) and
    not FileExists(ExpandConstant('{localappdata}\Programs\VOICEVOX\VOICEVOX.exe')) and
    not FileExists(ExpandConstant('{localappdata}\VOICEVOX\VOICEVOX.exe')) and
    not FileExists(ExpandConstant('{pf64}\VOICEVOX\VOICEVOX.exe')) and
    not FileExists(ExpandConstant('{pf32}\VOICEVOX\VOICEVOX.exe'));
end;
