# yoga-social-app

A small app that drafts, schedules, and publishes social media posts for a yoga studio, with routine comment replies. The owner and instructor review everything that needs a human.

Status: early development. The backend data model, post state machine, and job lock are in place. Other features follow the OpenSpec change in `openspec/changes/yoga-social-automation/`.

## Development

```
python3.12 -m venv .venv
.venv/bin/pip install -e ./backend pytest httpx
cd backend && ../.venv/bin/python -m pytest
```

Secrets are never committed. Configuration names are listed in `.env.example` (added with the deployment work).
