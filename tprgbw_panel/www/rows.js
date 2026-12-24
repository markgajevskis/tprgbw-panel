// Rows about single lamps, for the lists of the admin area.

import { element, shorten } from "./stage.js";

export function ago(seconds) {
  if (seconds < 120) return `${Math.round(seconds)} s`;
  return seconds < 7200 ? `${Math.round(seconds / 60)} min` : `${Math.round(seconds / 3600)} h`;
}

export const degrees = temperature => temperature === null ? "" : `${Math.round(temperature)} °C`;

const level = lqi => 1 + Math.min(2, Math.floor((lqi ?? 0) / 86));

/** Three bars for the link quality, 0 to 255. */
export function signal(lqi) {
  const bars = element("i", "bars", element("i", ""), element("i", ""), element("i", ""));
  bars.dataset.level = level(lqi);
  return bars;
}

/** In dBm if the stick tells that, else what the bars mean. */
export const strength = ({ lqi, rssi }) => rssi !== null ? `${rssi} dBm`.replace("-", "−")
  : lqi === null ? "unknown" : ["weak", "fair", "good"][level(lqi) - 1];

/** Stands in the place of the bars for a lamp on the cable. */
export const wire = () => element("i", "wire");

/** `cells` is a list of [class, text] or elements. */
export function row({ name, online }, letters, cells) {
  return element("li", online ? "" : "offline", element("span", "name", shorten(name, letters)),
    ...cells.map(cell => Array.isArray(cell) ? element("span", ...cell) : cell));
}
