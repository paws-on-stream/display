# paws-on-stream/display

Raspberry-Pi-Display-Client für **Paws on Stream**.

## Features

- Polling auf `GET /api/v1/messages/display/` (inkl. `since`-Tracking)
- Device-Registration via `POST /api/v1/devices/register/`
- Display-Feedback via `POST /api/v1/messages/{id}/displayed/`
- Harte Input-Sanitization vor Cache/Rendering
- Pygame-Renderer (Chat + Crawling)
- Theme-Loader mit JSON-Themes und Runtime-Switch
- Lokale Regie-API (`/api/killswitch`, `/api/pause`, `/api/resume`, `/api/clear`, `/api/skip`)
- SQLite-Cache + lokaler Medien-Cache
- Statisches und animiertes WebP mit Alpha und originalen Frame-Dauern
- Persistente Display-Ack-Retries und letzter gültiger Settings-Stand

## Setup

```bash
cp .env_example .env
poetry install --with dev
```

Hinweis: Für `pygame`-Text-Rendering wird aktuell **Python 3.12 oder 3.13** erwartet.

## Start

```bash
poetry run python -m display_client.main --dev-mode --luma-mode
```

Wichtige zusätzliche Env-Variablen für Dual-Output:

- `DISPLAY_INDEX` (default `0`) — Ziel-Display-Index für SDL Fullscreen
- `LUMA_DISPLAY_INDEX` (default `1`) — Ziel-Display-Index für den Luma-Output
- `LUMA_MODE` (default `true`) — aktiviert den synchronen Luma-Output

CLI-Override:

- `--luma-mode` aktiviert den zweiten, synchronen Output
- `--no-luma-mode` deaktiviert ihn wieder

Im `--dev-mode` bekommt der Luma-Output ein eigenes Fenster.

## Regie-API

Header: `X-Killswitch-Token: <token>`

- `POST /api/killswitch`
- `POST /api/killswitch/reset`
- `POST /api/pause`
- `POST /api/resume`
- `POST /api/clear`
- `POST /api/skip` — verwirft nur die aktuelle Nachricht und setzt die Queue fort
- `GET /health`
- `GET /readiness`

## Theme-Schema v2/v3 und Pygame-Templates

Jedes Theme liegt vollständig in einem eigenen Ordner. Bilder und Fonts werden
relativ zur `theme.json` aufgelöst:

```text
display_client/assets/themes/east13/
├── theme.json
├── chat-top.png
├── chat-middle.png
└── chat-bottom.png
```

Beispiel:

```json
{
  "schema_version": 2,
  "name": "east13",
  "canvas": { "background_color": "#333333" },
  "fonts": { "default": { "file": "freesansbold.ttf", "size": 24 } },
  "chat": {
    "position": { "x": 40, "y": 40 },
    "scale": 0.6,
    "max_width": 700,
    "max_visible_messages": 1,
    "background": {
      "color": "#a5f2fb",
      "frame": {
        "top": "chat-top.png",
        "middle": "chat-middle.png",
        "bottom": "chat-bottom.png"
      },
      "padding": { "x": 45, "y": 0 }
    },
    "template": {
      "elements": [
        { "field": "display_name", "style": "name", "margin_bottom": 4 },
        { "field": "content", "style": "message", "margin_bottom": 10 },
        { "field": "media", "style": "media" }
      ]
    },
    "styles": {
      "name": { "color": "#7c5cff", "font_size": 26, "bold": true },
      "message": { "color": "#000000", "font_size": 24, "wrap": true },
      "media": { "alignment": "center", "max_width": 600, "max_height": 300 }
    },
    "animation": { "fade_in_ms": 300, "fade_out_ms": 300 }
  },
  "ticker": {
    "position": { "x": 40, "y": -120 },
    "width": -80,
    "scale": 0.6,
    "background": {
      "color": "#1f2b3a",
      "border": { "color": "#38bdf8", "width": 2, "radius": 19 },
      "shadow": { "color": "#000000", "opacity": 0.35, "offset_x": 0, "offset_y": 12, "blur": 32 }
    },
    "text": { "color": "#ffffff", "font_size": 24 },
    "padding": { "x": 45, "y": 8 },
    "separator": "  •  "
  },
  "luma": { "mode": "opaque-content" }
}
```

Wenn Frame-Assets fehlen oder nicht geladen werden können, fällt der Renderer
automatisch auf Farbbubbles zurück.

Für Ticker mit Farb-Hintergrund sind `background.border` und
`background.shadow` optional. Sie definieren Kontur, Eckenradius und Schatten
im unskalierten Theme-Koordinatenraum. Fehlende Werte erhalten das bisherige
rechteckige Erscheinungsbild; der Schatten wird im Luma-Output nicht gezeichnet.

Lokale v2-Themes bleiben unterstützt. Zentrale Themes verwenden Schema v3 und
werden vollständig geprüft und erst danach atomar unter `THEME_CACHE_DIR`
aktiviert. Die letzte gültige Version bleibt erhalten. Die Fallback-Reihenfolge
ist: zentrale Version, gecachte Version desselben Themes, lokales `east13`,
lokales `east-default`. Für zentrale Themes sind Frame-Assets verpflichtend.

Der erwartete Settings-Vertrag des Web-Backends ist entweder flach:

```json
{
  "overlay_theme": "east13",
  "overlay_theme_version": "3.0.0",
  "overlay_theme_manifest_url": "https://themes.example/east13/3.0.0/theme.json"
}
```

oder mit `overlay_theme_package: {"version": "...", "manifest_url": "..."}`.
Manifest und Assets werden per GET geladen; die Asset-URLs werden relativ zur
Manifest-URL gebildet. Redirects werden abgelehnt. Der Host der Backend-URL ist
automatisch erlaubt, zusätzliche CDN-Hosts müssen in `ALLOWED_THEME_HOSTS`
stehen. Die Display-Authentifizierungsheader werden auch für diese GETs
verwendet. Downloads nutzen keine ausführbaren Theme-Inhalte und keine Pfade
außerhalb des Versionsordners.

Weitere Laufzeitvariablen:

- `THEME_CACHE_DIR` (default `./theme-cache`)
- `ALLOWED_THEME_HOSTS` (kommagetrennte zusätzliche Hosts)
- `RENDER_FPS` (default `50`)

`scroll_speed_px` behält aus Kompatibilitätsgründen seine bisherige Bedeutung
als Pixel pro Update bei 60 Hz. Der Renderer skaliert den Schritt auf die
konfigurierte Bildrate, sodass 50 Hz die sichtbare Crawling-Geschwindigkeit
nicht verändert. Der HDMI-Modus 1080p50 wird weiterhin außerhalb des Themes
konfiguriert.

Erlaubte Template-Felder sind `display_name`, `content`, `media` und
`sticker_emoji`. Freies HTML oder Python-Ausdrücke werden nicht ausgeführt.
`content` unterstützt `*bold*`, `_italic_`, `` `code` `` und `~~strike~~`.

## Medienvertrag

Der Display-Client akzeptiert für `photo`, `gif` und `sticker` ausschließlich
statische oder animierte WebP-Dateien. Normale Videos werden upstream abgelehnt.
Remote-Medienhosts müssen über `ALLOWED_MEDIA_HOSTS` freigegeben werden.
Downloads werden lokal gecacht; Animationen sind auf 10 Sekunden, 150 Frames,
1280×1280 Pixel und 10 MB begrenzt.

## Tests & Lint

```bash
poetry run ruff check .
poetry run ruff format --check .
poetry run pytest -q
```

## Raspberry-Pi-Releases und Installation

Produktivgeräte werden nicht per `git pull` und nicht über Poetry gestartet.
Ein Git-Tag wie `v2026.07.21-1` erzeugt über GitHub Actions ein versioniertes
ARM64-Release mit Anwendung, lokalen Fallback-Themes und allen gesperrten
Python-Wheels:

```text
paws-display-2026.07.21-1-linux-aarch64.tar.gz
paws-display-2026.07.21-1-linux-aarch64.tar.gz.sha256
install.sh
```

Installation aus einem öffentlichen GitHub-Release:

```bash
curl -LO https://github.com/paws-on-stream/display/releases/download/v2026.07.21-1/install.sh
sudo bash install.sh install --version 2026.07.21-1
```

Alternativ können Archiv und Prüfsummendatei zuerst auf den Pi kopiert werden:

```bash
scp paws-display-2026.07.21-1-linux-aarch64.tar.gz* pi@DISPLAY-IP:/tmp/
ssh pi@DISPLAY-IP sudo /usr/local/sbin/paws-display-install install \
  --version 2026.07.21-1 \
  --artifact /tmp/paws-display-2026.07.21-1-linux-aarch64.tar.gz
```

Der Installer prüft Architektur und SHA-256, installiert in ein neues
Release-Verzeichnis, baut die virtuelle Umgebung ausschließlich aus dem
mitgelieferten Wheelhouse und schaltet anschließend den `current`-Symlink
atomar um. Schlägt der Readiness-Check fehl, wird das vorherige Release wieder
aktiviert. Manuelles Rollback:

```bash
sudo /usr/local/sbin/paws-display-install rollback 2026.07.21-1
```

Persistente Daten werden nicht in Releases gespeichert:

```text
/opt/paws-on-stream/releases/       unveränderliche Releases
/opt/paws-on-stream/current         aktives Release
/etc/paws-on-stream/display.env     Gerätekonfiguration und Secrets
/var/lib/paws-on-stream/            Datenbank, Medien- und Theme-Cache
```

Beim ersten Lauf übernimmt der Installer eine vorhandene `.env`, Datenbank und
Medien aus `/opt/paws_on_stream/display`, ohne die alte Installation zu
löschen. Ist noch keine Konfiguration vorhanden, wird eine Vorlage angelegt und
der Dienst aus Sicherheitsgründen noch nicht gestartet.

Lokaler Testbau ohne Wheels:

```bash
SKIP_WHEELS=true scripts/build_release.sh test-1
```
