"""The Doppler shift a satellite's downlink arrives with, from the plugin's
propagator (predict.py, SGP4). The range rate is the range's change over one
second centred on t, so it carries no lag.
"""
from oasis.plugins.satellites import predict

C_KMS = 299792.458
HALF_S = 0.5


def range_rate(sat, station, t):
    """km/s, positive going away; None when SGP4 refuses."""
    a, b = predict.ecef(sat, t - HALF_S), predict.ecef(sat, t + HALF_S)
    if a is None or b is None:
        return None
    return (predict.look(station, b)[2] - predict.look(station, a)[2]) / (2 * HALF_S)


def heard_hz(nominal_hz, rate_kms):
    """Where a downlink sent at nominal_hz is heard, at that range rate."""
    return nominal_hz * (1.0 - rate_kms / C_KMS)
