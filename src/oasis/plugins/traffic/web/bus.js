// The traffic bus (oasis-traffic, port 8088): what is heard on the air. Only a
// page that subscribes opens it; a plugin that reads it requires traffic.

import { createBus } from '/js/events.js';

export const traffic = createBus(8088);
