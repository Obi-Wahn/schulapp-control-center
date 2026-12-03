@echo off
rem Startet die Schulapp-Zentrale unter Windows: doppelklicken.
setlocal
cd /d "%~dp0"

if not exist "starten.py" (
    echo starten.py fehlt neben dieser Datei.
    echo Wahrscheinlich wurde sie direkt im ZIP geoeffnet. Das ZIP erst
    echo entpacken: Rechtsklick, "Alle extrahieren". Dann die Startdatei
    echo im entpackten Ordner oeffnen.
    echo.
    pause
    exit /b 1
)

rem "py" bringt der Installer von python.org mit. "python" allein kann der
rem leere Platzhalter aus dem Microsoft Store sein, der faellt beim Test heraus.
set "PYTHON="
py -3 -c "pass" >nul 2>nul && set "PYTHON=py -3"
if not defined PYTHON python -c "pass" >nul 2>nul && set "PYTHON=python"
if not defined PYTHON python3 -c "pass" >nul 2>nul && set "PYTHON=python3"

if not defined PYTHON (
    echo Python wurde nicht gefunden.
    echo Bitte von https://www.python.org/downloads/ installieren.
    echo Danach diese Datei erneut oeffnen.
    echo.
    pause
    exit /b 1
)

%PYTHON% starten.py %*
if errorlevel 1 (
    echo.
    pause
)
