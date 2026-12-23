"""Install and remove SURVEY. Run as root by the worker.

Nothing of its own to install: no packages, no units. Its record, data/survey/survey.db,
is made by oasis-web on first use and kept when the plugin is removed (the operator's).
"""


def install(ctx):
    return ctx.step("survey: nothing to install; its record is made on first use")


def remove(ctx):
    return ctx.step("survey removed: data/survey/survey.db is kept")
