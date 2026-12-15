@echo off
REM ===================================================================
REM  Dokument-Anonymisierer einrichten
REM
REM  Einmal per Doppelklick starten (aus dem entpackten Ordner heraus).
REM  Kopiert das Programm nach %LOCALAPPDATA%\Programs\Anonymisierer und
REM  legt Verknuepfungen auf dem Desktop und im Startmenue an.
REM  Python wird NICHT gebraucht. Adminrechte auch nicht.
REM
REM  Warum dieser Ort: Desktop und Dokumente liegen an der Uni oft auf
REM  dem Netzlaufwerk. Ein Programm von dort startet langsam (jede Datei
REM  wird vom Virenscanner geprueft) und scheitert teils an Richtlinien.
REM  Die Schluessel liegen getrennt davon in %LOCALAPPDATA%\Anonymisierer
REM  und bleiben bei einem Update erhalten.
REM ===================================================================
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist "Anonymisierer.exe" (
    echo [FEHLER] Anonymisierer.exe wurde in diesem Ordner nicht gefunden.
    echo Bitte die zip-Datei zuerst vollstaendig entpacken
    echo ^(Rechtsklick - Alle extrahieren^) und dann diese Datei
    echo im entpackten Ordner starten.
    pause
    exit /b 1
)

set ZIEL=%LOCALAPPDATA%\Programs\Anonymisierer
echo.
echo Das Programm wird eingerichtet in:
echo   %ZIEL%
echo.

if /i "%~dp0"=="%ZIEL%\" goto verknuepfungen

if exist "%ZIEL%" rmdir /s /q "%ZIEL%"
robocopy "%~dp0." "%ZIEL%" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
    echo [FEHLER] Kopieren fehlgeschlagen. Ist der Anonymisierer noch geoeffnet?
    echo Bitte schliessen und erneut versuchen.
    pause
    exit /b 1
)

:verknuepfungen
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s = New-Object -ComObject WScript.Shell;" ^
  "foreach ($ort in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {" ^
  "  $l = $s.CreateShortcut((Join-Path $ort 'Dokument-Anonymisierer.lnk'));" ^
  "  $l.TargetPath = '%ZIEL%\Anonymisierer.exe';" ^
  "  $l.WorkingDirectory = '%ZIEL%';" ^
  "  $l.Description = 'Dokument-Anonymisierer';" ^
  "  $l.Save() }"

echo.
echo ==========================================
echo   FERTIG
echo ==========================================
echo.
echo Der Anonymisierer startet ueber die Verknuepfung
echo "Dokument-Anonymisierer" auf dem Desktop oder im Startmenue.
echo.
echo Voraussetzung: LM Studio ist installiert (https://lmstudio.ai).
echo Das KI-Modell laedt der Anonymisierer beim Start selbst.
echo.
echo Den entpackten Ordner koennen Sie jetzt loeschen.
echo.
pause
