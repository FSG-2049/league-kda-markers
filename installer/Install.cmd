@echo off
rem Installs League Prep for your Windows user: the files go to %LOCALAPPDATA%\League Prep, and Adobe's extensions
rem folder gets a link to the panel in it. Running it again updates the files and keeps your saved builds.
setlocal
set "SRC=%~dp0app"
set "HOME=%LOCALAPPDATA%\League Prep"
set "LINK=%APPDATA%\Adobe\CEP\extensions\com.kdamarkers.panel"
if not exist "%SRC%\panel\CSXS\manifest.xml" (
  echo The "app" folder is missing. Unzip the whole download first, then run Install.cmd again.
  pause
  exit /b 1
)
xcopy "%SRC%" "%HOME%\" /e /i /q /y >nul || (echo Couldn't copy the files. & pause & exit /b 1)
if not exist "%APPDATA%\Adobe\CEP\extensions" mkdir "%APPDATA%\Adobe\CEP\extensions"
rem An older link is removed on its own, never followed. A real folder is left alone.
if exist "%LINK%" rmdir "%LINK%" 2>nul
if exist "%LINK%" (echo There is already a folder at "%LINK%". Move it away, then run this again. & pause & exit /b 1)
mklink /J "%LINK%" "%HOME%\panel" >nul || (echo Couldn't add the panel to Premiere. & pause & exit /b 1)
rem Adobe only loads panels from its own store unless this is on (one switch per CEP version).
for /l %%v in (9,1,16) do reg add "HKCU\Software\Adobe\CSXS.%%v" /v PlayerDebugMode /t REG_SZ /d 1 /f >nul
echo.
echo Installed. Restart Premiere, then open Window ^> Extensions ^> KDA Markers.
echo It also needs Python and ffmpeg: see the README. The gear in the panel has "Test the setup".
echo.
pause
