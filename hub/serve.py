"""Production web server: `python serve.py`. Listens on this computer only; Caddy
in front of it provides HTTPS and is the only thing the network can reach."""
from waitress import serve

from hubsite.wsgi import application
from django.conf import settings

if __name__ == "__main__":
    serve(
        application, listen="127.0.0.1:8000", threads=8, ident=None,
        max_request_body_size=settings.MAX_CAPTURE_BYTES,
        # Believe the visitor's address and https only when Caddy says so.
        trusted_proxy="127.0.0.1", trusted_proxy_count=1,
        trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"},
        clear_untrusted_proxy_headers=True,
    )
