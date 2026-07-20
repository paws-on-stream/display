# paws-on-stream/display

Raspberry-Pi-Display-Client für **Paws on Stream**.

## Features

- Polling auf `GET /api/v1/messages/display/` (inkl. `since`-Tracking)
- Device-Registration via `POST /api/v1/devices/register/`
- Display-Feedback via `POST /api/v1/messages/{id}/displayed/`
- Harte Input-Sanitization vor Cache/Rendering
- Pygame-Renderer (Chat + Crawling)
- Theme-Loader mit JSON-Themes und Runtime-Switch
- Lokale Regie-API (`/api/killswitch`, `/api/pause`, `/api/resume`, `/api/clear`)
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
- `GET /health`
- `GET /readiness`

## Theme-Schema v2 und Pygame-Templates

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
    "background": { "color": "#1f2b3a" },
    "text": { "color": "#ffffff", "font_size": 24 },
    "padding": { "x": 45, "y": 8 },
    "separator": "  •  "
  },
  "luma": { "mode": "opaque-content" }
}
```

Wenn Frame-Assets fehlen oder nicht geladen werden können, fällt der Renderer
automatisch auf Farbbubbles zurück.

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
