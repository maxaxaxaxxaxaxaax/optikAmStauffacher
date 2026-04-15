# Lokaler Webserver fuer den Showroom (benoetigt Python).
# Im Browser oeffnen: http://127.0.0.1:8080/
# Beenden: In diesem Fenster Strg+C

$ErrorActionPreference = "Stop"
$root = Join-Path $PSScriptRoot "dist\showroom"
if (-not (Test-Path $root)) {
    Write-Host "dist\showroom fehlt. Bitte zuerst ausfuehren: python build_catalog.py" -ForegroundColor Red
    exit 1
}
Set-Location $root
Write-Host "Showroom: http://127.0.0.1:8080/" -ForegroundColor Green
Write-Host "Strg+C zum Beenden." -ForegroundColor Gray
python -m http.server 8080
