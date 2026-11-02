@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo Construction des executables Windows - Python 64 bits et Internet requis.
if exist ".venv\Scripts\python.exe" goto build
py -3 -m venv .venv
if errorlevel 1 goto failed
:build
".venv\Scripts\python.exe" -m pip install -r requirements.txt "pyinstaller>=6.16,<7"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed --name TechProcess app.py
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --console --name TechProcessServeur app.py
if errorlevel 1 goto failed
echo.
echo Application : dist\TechProcess\TechProcess.exe
echo Service central : dist\TechProcessServeur\TechProcessServeur.exe
echo Distribuez chaque dossier complet, pas seulement le fichier EXE.
echo Conservez les informations de licence des composants Qt fournis.
pause
exit /b 0
:failed
echo Construction interrompue. Conservez les messages pour votre prestataire.
pause
exit /b 1
