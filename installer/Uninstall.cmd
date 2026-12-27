@echo off
rem Takes the panel out of Premiere. Saved builds, Python and ffmpeg stay in %LOCALAPPDATA%\League Prep; delete that folder yourself if you don't want them.
set "LINK=%APPDATA%\Adobe\CEP\extensions\com.kdamarkers.panel"
if exist "%LINK%" rmdir "%LINK%" 2>nul
if exist "%LINK%" (echo "%LINK%" is a real folder, not the link this installer makes. Left as is. & pause & exit /b 1)
echo Removed. Restart Premiere. Your saved builds, Python and ffmpeg are still in "%LOCALAPPDATA%\League Prep". Delete that folder to remove them too.
pause
