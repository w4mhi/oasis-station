"""gunicorn settings for oasis-web.service.

One worker process: the server keeps per-process state, and a second worker
would be a second copy of it. Four threads serve the short API calls; long-lived
streams never go through this server (they connect to their own daemons).
"""
import os

bind = f"0.0.0.0:{os.environ.get('OASIS_PORT', '8083')}"
workers = 1
threads = 4
worker_class = "gthread"
accesslog = "-"
