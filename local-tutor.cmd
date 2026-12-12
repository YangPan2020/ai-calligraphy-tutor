@echo off
pushd "%~dp0"
powershell.exe -NoProfile -File "%~dp0start.ps1" -CameraPreview -RotateCamera
set "APP_EXIT=%errorlevel%"
popd
exit /b %APP_EXIT%
