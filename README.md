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

## Setup

```bash
cp .env_example .env
poetry install --with dev
```

## Start

```bash
poetry run python -m display_client.main --dev-mode
```

## Regie-API

Header: `X-Killswitch-Token: <token>`

- `POST /api/killswitch`
- `POST /api/killswitch/reset`
- `POST /api/pause`
- `POST /api/resume`
- `POST /api/clear`

## Tests & Lint

```bash
poetry run ruff check .
poetry run ruff format --check .
poetry run pytest -q
```

