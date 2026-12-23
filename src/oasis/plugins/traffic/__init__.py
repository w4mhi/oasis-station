"""oasis-traffic: the bus for what is heard on the air (decided 2026-10-02).

oasis-state is the control bus: devices, connections, services, their health.
What the radios hear (aircraft, APRS stations, NWR alerts) is content, at the
producers' pace, and goes here instead, so a busy sky never weighs on the
station's control: health on oasis-state, content on oasis-traffic.

  oasis-traffic           the bus: the same server as oasis-state (socket +
                          Server-Sent Events), its own socket and port 8088,
                          state.TrafficState. It stores nothing.
  oasis-traffic-sources   the sources: each installed plugin's adapter between
                          its decoder and the bus (manifest "traffic"), the way
                          oasis-detect hosts the plugins' detection for
                          oasis-state. A source restarting never drops a
                          subscriber's connection.

Every station heard is its own retained value (traffic.<source>.<id>): a page
that opens late gets everyone heard now; a station not heard any more is
removed ({"gone": true}), which deletes its retained value.
"""
# Its own runtime directory: systemd removes /run/oasis whenever oasis-state
# stops (RuntimeDirectory=oasis), and the traffic socket would go with it.
SOCKET = "/run/oasis-traffic/traffic.sock"
PORT = 8088
