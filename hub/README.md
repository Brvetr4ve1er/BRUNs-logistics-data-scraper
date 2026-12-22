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
uv run pytest -q
```
