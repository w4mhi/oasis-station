"""The WSGI entry point gunicorn loads: `oasis.wsgi:app`."""
from oasis.server.app import create_app

app = create_app()
