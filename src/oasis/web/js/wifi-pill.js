// wifi-pill.js
// -----------------------------------------------------------------------------
// Shared Wi-Fi status-pill logic for the dashboard and the kiosk, so the two
// pills stay identical: same text, same colour scheme, same signal
// thresholds. Each page maps the returned `tone` to its own theme colour vars via
// matching `.wtone-*` CSS, but the decision lives here once.
//
// Pill scheme (both pages):
//   AP fallback     → text "OASIS", tone 'ap'      (blue)
//   client link     → text = SSID,  tone by signal (green ≥66 / amber ≥33 / red <33;
//                                    'unknown' = neutral when the % isn't available)
//   not connected   → text "Wi-Fi", tone 'none'    (dim)
//
// The signal % drives the COLOUR only — it is never rendered as text.
// Signal (nmcli SIGNAL, 0–100) → degradation tone. null/undefined → 'unknown'.
function oasisWifiTone(sig) {
  if (sig == null || isNaN(sig)) return 'unknown';
  return sig >= 66 ? 'strong' : sig >= 33 ? 'med' : 'weak';
}

// (status from /api/wifi/status, optional in-use signal %) → {text, tone} for the
// pill, or null when the pill should be hidden (non-Linux / helper absent).
function oasisWifiPill(status, signal) {
  if (!status || !status.supported) return null;
  if (status.mode === 'ap') return { text: 'OASIS', tone: 'ap' };
  if (status.mode === 'client' && status.ssid) {
    return { text: status.ssid, tone: oasisWifiTone(signal) };
  }
  return { text: 'Wi-Fi', tone: 'none' };
}

// Signal (0-100) -> how many of four bars are lit. It lives beside the tone
// ladder because it answers the same question at a different resolution, and
// because a private copy of this arithmetic once lived in the picker: two
// ladders are free to disagree about whether 74% is
// three bars or four, which is the same defect as two probes naming one
// network two ways.
//
// 0 is NO ANSWER, never a terrible link -- a caller with no reading draws
// four dim bars, not one lit one. "There is a link" and "how strong" are
// separate claims and only the second one is missing.
function oasisWifiBars(sig) {
  if (sig == null || isNaN(sig)) return 0;
  return sig >= 75 ? 4 : sig >= 50 ? 3 : sig >= 25 ? 2 : 1;
}

export { oasisWifiTone as wifiTone, oasisWifiPill as wifiPill, oasisWifiBars as wifiBars };
