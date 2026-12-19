@echo off
pushd "%~dp0" || exit /b 1
start "" "..\runtime\pythonw.exe" -B -E -s -X utf8 "%~dp0sheetlab.py" %*
popd
