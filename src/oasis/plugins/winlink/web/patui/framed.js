// In <head>, before first paint: inside OASIS's WINLINK panel the page is
// framed, and oasis.css lays it out for the frame (no footer, full width).
try { if (window.self !== window.top) document.documentElement.setAttribute('data-oasis-framed', '1'); } catch (e) { /* standalone */ }
