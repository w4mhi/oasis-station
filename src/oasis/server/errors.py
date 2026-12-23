"""Error replies in the station's language.

Every API error is {"ok": false, "code": ..., "error": ...}: the code is stable
for programs and tests, the error is error.<code> rendered for the operator.
"""
from flask import jsonify

from oasis.common import texts


def fail(status, code, **values):
    return jsonify({"ok": False, "code": code,
                    "error": texts.render(f"error.{code}", **values)}), status


def refused(exc, status=400):
    """A CodedError as a reply."""
    return fail(status, exc.code, **exc.values)
