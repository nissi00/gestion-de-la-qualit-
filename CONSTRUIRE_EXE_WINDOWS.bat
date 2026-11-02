@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo Construction de Tech Process avec lanceur de mises a jour.
echo Windows, Python 64 bits et Internet sont necessaires cette premiere fois.
if exist ".venv\Scripts\python.exe" goto build
py -3 -m venv .venv
if errorlevel 1 goto failed
:build
".venv\Scripts\python.exe" -m pip install -r requirements-build.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "from version import APP_VERSION; print(APP_VERSION)" > .build-version.tmp
if errorlevel 1 goto failed
set /p TP_BUILD_VERSION=<.build-version.tmp
del .build-version.tmp
".venv\Scripts\python.exe" scripts\build_release.py --version "%TP_BUILD_VERSION%" --output release-out
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\smoke_release.py --directory release-out
if errorlevel 1 goto failed
echo.
echo Construction et verification terminees.
echo Installation initiale : release-out\TechProcess-Installation-%TP_BUILD_VERSION%.zip
echo Extraire ce paquet puis lancer TechProcessDemarrer.exe.
echo Service central : release-out\TechProcess-Serveur-%TP_BUILD_VERSION%.zip
echo La publication depuis GitHub et le partage doit etre configuree une seule fois.
pause
exit /b 0
:failed
echo Construction ou verification interrompue. Aucune version n'est publiee.
echo Conservez les messages pour votre prestataire.
pause
exit /b 1
