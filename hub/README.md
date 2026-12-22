# Field hub

The travel app: phones photograph documents, this hub reads them and people check them.
Design and contracts: [`docs/adr/0001-field-architecture.md`](../docs/adr/0001-field-architecture.md).

## Develop

```sh
cd hub
uv sync
export HUB_DEV=1                       # plain http on localhost
uv run python manage.py setup_hub      # database, key, first admin
uv run python manage.py runserver      # office pages at /, phone app at /m/
uv run python manage.py worker         # second terminal: opens and reads photos
uv run pytest -q                       # -m "not ocr" leaves out the slow reading tests
node --test "tests/e2e/*.test.js"      # phone and office in a real browser; needs Node with Playwright
```

`tests/test_ops_deploy.py` runs the Windows scripts on Linux with stand-ins. It is skipped without `pwsh`, `restic`
and root; `tests/test_ops_proxy.py` is skipped without `caddy`.

## Install and run in the office

- [Install](../docs/hub/install.md) on a Windows 11 PC
- [Before real documents](../docs/hub/before-real-documents.md): law, protection and tests
- Daily use in [English](../docs/hub/daily-use.md) and [French](../docs/hub/daily-use.fr.md)
- [Emergencies](../docs/hub/emergencies.md)
