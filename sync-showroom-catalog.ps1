# CSV -> catalog.json -> Dick Moby (Shopify): Titel, Bilder, Texte.
# Nach Aenderung an: CSV\Merge\Showroom_Komplett - Showroom_Komplett.csv.csv

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
python sync_showroom_catalog.py
exit $LASTEXITCODE
