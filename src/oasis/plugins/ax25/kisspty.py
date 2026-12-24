"""The name kissattach opens: a link to a pty, replaced in one step."""
import os


def publish(slave_name, link):
    tmp = link + ".new"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    os.symlink(slave_name, tmp)
    os.replace(tmp, link)
