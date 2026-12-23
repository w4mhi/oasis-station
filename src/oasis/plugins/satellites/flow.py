"""The satellites service's flow: the samples oasis-satellites counts into its
/run file (common/flowfile.py), read in oasis-detect (manifest "provides");
publishes satellites.flow (activity). Not flowing while running is SILENT.
"""
from oasis.common import flowfile

PATH = "/run/oasis-satellites/flow.json"
TOPIC = "satellites.flow"


class Flow(flowfile.Provider):
    def __init__(self, kinds, publish, watcher=None, start=True):
        super().__init__(TOPIC, PATH, publish, start=start)
