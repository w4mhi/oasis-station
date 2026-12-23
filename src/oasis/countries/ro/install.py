"""Install and remove the Romanian pack. Run as root by the worker.

The pack's band plan ships with oasis; installing adds no data.
"""


def install(ctx):
    ctx.step("Pachetul România: planul de benzi ANCOM (ro-ancom) este inclus")


def remove(ctx):
    ctx.step("Pachetul România a fost eliminat")
