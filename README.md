# Optik Showroom (statisch, WordPress-tauglich)

Der Showroom liest Daten aus dem Ordner **BilderShowroomMuster** (Unterordner je Modell mit `.txt` + Bildern) und erzeugt eine statische Website unter `dist/showroom/`.

## Build

Voraussetzung: Python 3.10+.

1. Rohdaten liegen unter einem der folgenden Pfade (das Skript nimmt den ersten vorhandenen Ordner):
   - `SHOWROOM_SOURCE` (Umgebungsvariable)
   - `data/BilderShowroomMuster` im Projekt

2. Build ausführen:

```powershell
cd OptikAmStauffacher
python build_catalog.py
```

Optional eigene Quelle und Ausgabe:

```powershell
python build_catalog.py --source "D:\daten\BilderShowroomMuster" --out "dist\showroom"
```

Ergebnis: `dist/showroom/` mit `index.html`, `app.js`, `styles.css`, `catalog.json` und `assets/<slug>/img_01.jpg` usw. (Dateinamen ohne Umlaute, portabel für Webserver).

## Lokal testen

`catalog.json` wird per `fetch` geladen — im Browser **nicht** zuverlässig über `file://`. Kurz einen lokalen Server starten:

```powershell
cd dist\showroom
python -m http.server 8080
```

Alternativ im Projektordner: `.\serve-showroom.ps1` (macht dasselbe).

**Wichtig:** Die URL muss den **Port** enthalten: `http://127.0.0.1:8080/` — nicht nur `http://127.0.0.1/` (Port 80). **ERR_CONNECTION_REFUSED** bedeutet meist: kein Server gestartet oder falscher Port; den Server im Terminal offen lassen und mit Strg+C beenden.

Dann im Browser: `http://127.0.0.1:8080/`

## WordPress einbinden

### Dateien hochladen

Den **gesamten Inhalt** von `dist/showroom/` per FTP/SFTP oder Dateimanager in ein festes Verzeichnis auf dem Server legen, zum Beispiel:

- `https://ihre-domain.ch/showroom/` (Document Root Unterordner `showroom/`), oder
- `wp-content/uploads/optik-showroom/` (nur wenn der Webserver Dateien dort direkt ausliefert — oft ja).

Wichtig: **Ordnerstruktur beibehalten** (`index.html`, `catalog.json`, `assets/…`).

### Variante A: Direktlink (empfohlen für wenig Aufwand)

Eine normale WordPress-**Seite** anlegen und einen Menüpunkt „Showroom“ mit URL  
`https://ihre-domain.ch/showroom/` (bzw. der gewählte Pfad) verknüpfen. Der Showroom läuft als eigenständige statische Seite; Theme-Styles greifen dort nicht ein — das ist beabsichtigt für ein konsistentes Layout.

### Variante B: iframe in einer WP-Seite

Auf einer beliebigen Seite im Block-Editor einen **Benutzerdefiniertes-HTML**-Block einfügen:

```html
<iframe
  src="https://ihre-domain.ch/showroom/"
  title="Brillen-Showroom"
  style="width:100%;min-height:75vh;border:0;display:block;"
  loading="lazy"
></iframe>
```

Höhe bei Bedarf anpassen (`min-height` oder feste `height`). Nachteil: eigener Scrollbereich innerhalb des iframes.

### Cache

Wenn ein **Cache-Plugin** aktiv ist und Sie `catalog.json` oder Bilder aktualisieren, Cache für diese URLs leeren oder Dateinamen versionieren (z. B. `?v=2` an die iframe-`src` anhängen). Statische Dateien sollten nach Upload sichtbar sein; bei aggressivem Caching ggf. Ausnahme für `/showroom/` konfigurieren.

## Projektdateien

| Pfad | Rolle |
|------|--------|
| `build_catalog.py` | Import aus Rohdatenordner, Kopieren der Assets, `catalog.json` |
| `showroom/` | Vorlagen für HTML/JS/CSS (werden nach `dist/showroom/` kopiert) |
| `dist/showroom/` | **Deploy-fertige** Ausgabe (nach Build) |
