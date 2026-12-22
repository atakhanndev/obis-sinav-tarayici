@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PORT=8000"

echo [1/4] Proje klasoru: %CD%

if not exist "data" (
    mkdir "data"
    echo [BILGI] Eksik olan data klasoru olusturuldu.
)

set "ENTRY="
if exist "main.py" (
    for %%F in ("main.py") do if %%~zF GTR 0 set "ENTRY=main:app"
)
if not defined ENTRY if exist "main_anon.py" (
    for %%F in ("main_anon.py") do if %%~zF GTR 0 set "ENTRY=main_anon:app"
)

if not defined ENTRY (
    echo.
    echo [HATA] main_anon.py veya main.py bulunamadi ya da icerigi bos ^(0 byte^).
    echo Klasordeki Python dosyalari:
    dir /b *.py 2>nul
    pause
    exit /b 1
)

set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not defined PY (
    where py >nul 2>&1 && set "PY=py"
)
if not defined PY (
    where python >nul 2>&1 && set "PY=python"
)

if not defined PY (
    echo.
    echo [HATA] Python bulunamadi. PATH ayarini veya venv klasorunu kontrol edin.
    pause
    exit /b 1
)

echo [2/4] Kullanilan Python: %PY%
echo [3/4] Giris noktasi: %ENTRY%
set "SSL_ARGS="
set "PROTO=http"
if exist "certs\cert.pem" if exist "certs\key.pem" (
    set "SSL_ARGS=--ssl-certfile certs\cert.pem --ssl-keyfile certs\key.pem"
    set "PROTO=https"
)
echo [4/4] Sunucu baslatiliyor... (Kapatmak icin Ctrl+C)
echo.
echo   PC (Klasik) : %PROTO%://://127.0.0.1:%PORT%/
echo   PC (Anonim) : %PROTO%://://127.0.0.1:%PORT%/anon
echo.
echo   Telefon (ayni Wi-Fi veya iPhone hotspot):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4" ^| findstr /v /c:"169.254."') do (
    for /f "tokens=1" %%b in ("%%a") do (
        echo     Klasik : %PROTO%://://%%b:%PORT%/
        echo     Anonim : %PROTO%://://%%b:%PORT%/anon
    )
)
echo.
echo   (Telefonda acilmazsa: ortak Wi-Fi engelliyor olabilir veya 8000 portu
echo    Guvenlik Duvarinda kapali olabilir.)
echo.

"%PY%" -m uvicorn %ENTRY% --host 0.0.0.0 --port %PORT% --reload %SSL_ARGS%
if errorlevel 1 (
    echo.
    echo [HATA] Sunucu baslatilamadi. Yukaridaki hata mesajini buraya yapistir.
    pause
    exit /b 1
)
pause