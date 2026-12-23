"""Development server: `python -m oasis.server`. On a station, gunicorn runs it."""
import os

from oasis.server.app import create_app

if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.environ.get("OASIS_PORT", "8083")))
