@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Tech Process - Demo Pilotage des affaires
echo TECH PROCESS - Demo Pilotage des affaires - base 0.2.88
echo Donnees fictives. Aucun mail envoye.
echo.
if exist ".venv\Scripts\python.exe" goto dependencies
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv .venv
    if errorlevel 1 goto failed
    goto dependencies
)
where python >nul 2>nul
if errorlevel 1 goto no_python
python -m venv .venv
if errorlevel 1 goto failed
:dependencies
".venv\Scripts\python.exe" -c "import PySide6" >nul 2>nul
if not errorlevel 1 goto launch
echo Installation des composants graphiques : Internet necessaire cette premiere fois.
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
:launch
".venv\Scripts\python.exe" app.py --demo --data-dir "%LOCALAPPDATA%\TechProcess\demonstration-pilotage-affaires"
if errorlevel 1 goto failed
exit /b 0
:no_python
echo Installez Python 3.11 ou plus recent en version 64 bits.
echo Recommandation pour ce pilote : Python 3.12.
echo Source officielle : https://www.python.org/downloads/windows/
echo Cochez l'ajout de Python au PATH, puis relancez ce fichier.
pause
exit /b 1
:failed
echo.
echo Installation ou lancement interrompu. Conservez les messages ci-dessus pour votre prestataire.
echo Verifiez Python 64 bits et l'acces Internet pour l'installation initiale.
pause
exit /b 1
