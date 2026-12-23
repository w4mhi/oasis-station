"""Web-only feature. The operator keeps incident records across removal."""


def install(ctx):
    return ctx.step("EOC: the shared incident log is created on first use")


def remove(ctx):
    return ctx.step("EOC removed: data/eoc/eoc.db is kept")


def install_aprs(ctx):
    return ctx.step("EOC uses the APRS login and GrayWolf's existing message settings")


def remove_aprs(ctx):
    return ctx.step("EOC APRS disabled, incident history retained")
