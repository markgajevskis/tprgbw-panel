// The page of a single lamp: what is known about it, how it has been doing, and what has happened to it.

import { on, send } from "./link.js";
import { ago, signal, strength } from "./rows.js";
import { element, onPress, shorten, svg } from "./stage.js";

const ASK_EVERY = 10_000, LET_GO = 15_000;  // milliseconds until new values are fetched, and until a chosen time is left again
const RIGHT = 520, LEFT = 40, WIDTH = RIGHT - LEFT, HEIGHT = 306, BOTTOM = 50;  // the last one is for the time below the graphs
const ENTRY = 18;                           // height of a line in the log
const DARK_BELOW = 10.8;                    // volts, from there on a lamp switches its light off
// The range is always there, and grows by this step if the values need more.
const GRAPHS = {
  quality: { title: "Link quality at the stick", unit: "of 255", digits: 0, range: [0, 255], step: 255 },
  temperature: { title: "Temperature", unit: "°C", digits: 1, range: [25, 35], step: 5 },
  supply: { title: `Supply. The light goes off below ${DARK_BELOW} V`, unit: "V", digits: 1, range: [10.5, 12.5], step: .5, limit: DARK_BELOW },
};
const $ = id => document.getElementById(`lamp-${id}`);
const picture = $("graphs"), buttons = [...document.querySelectorAll("#tab-lamp [data-hours]")];

let lamp = null;    // what is known about it now
let since = 0;      // how long drop-outs have been counted, in seconds
let hours = 24;
let past = null;    // its history over these hours
let picked = null;  // the column under the finger
let letGo;

const number = (value, digits) => value.toFixed(digits).replace("-", "−");
const cut = (text, letters) => text.length > letters ? `${text.slice(0, letters - 1)}…` : text;
const overZigbee = () => lamp.zigbee !== false;  // null means that nobody knows yet

// --- on the left

function state() {
  if (!lamp.online) return `OFFLINE for ${ago(lamp.seen)}`;
  if (lamp.updating) return "A firmware update is running";
  return `On ${!lamp.wired ? "Zigbee" : overZigbee() ? "Zigbee and cable" : "the cable"}, heard ${ago(lamp.seen)} ago`;
}

function way({ stops }) {
  if (!stops) return "unknown";
  if (stops.length > 2) return `via ${stops.length} lamps`;
  return stops.length ? `via ${stops.map(name => shorten(name, stops.length > 1 ? 6 : 13)).join(", ")}` : "direct";
}

function facts() {
  const { address, dropouts, failed_updates: failed, firmware, id, lowest, lqi, running, volts } = lamp, radio = overZigbee() && lamp.online;
  return [
    radio && ["Signal", signal(lqi), strength(lamp)],
    radio && ["From the stick", way(lamp)],
    lamp.wired && ["Cable address", address],
    volts !== null && ["Supply", `${number(volts, 1)} V, min ${number(lowest, 1)} V`],
    running !== null && ["Switched on", `${ago(running)} ago`],
    firmware !== null && ["Firmware", `v${firmware}`],
    ["Drop-outs", `${dropouts} in ${ago(since)}`],
    failed > 0 && ["Failed updates", failed],
    !id.startsWith("cable-") && ["Zigbee", id],
  ].filter(Boolean).map(([name, ...values]) => element("li", "", element("span", "", name), ...values));
}

function drawLog() {
  const room = Math.floor($("log").clientHeight / ENTRY);  // whole lines only, the newest ones
  $("log").replaceChildren(...(past?.log ?? []).slice(0, room).map(({ when, what }) =>
    element("li", "", element("span", "", when), " ", cut(what, 22))));
}

// --- the graphs, one above the other on the same time axis

const column = i => LEFT + i * WIDTH / past.labels.length;
const known = values => values.filter(value => value !== null);

/** Joins neighbours, and leaves a gap where nothing is known. */
function line(values, height) {
  const at = i => `${column(i + .5).toFixed(1)},${height(values[i]).toFixed(1)}`;
  return values.map((value, i) => {
    if (value === null) return "";
    const [before, after] = [values[i - 1] ?? null, values[i + 1] ?? null].map(other => other !== null);
    return `${before ? "L" : "M"}${at(i)}${before || after ? "" : "h0"}`;
  }).filter(Boolean).join(" ");
}

function graph(name, now, top, bottom) {
  const { title, unit, digits, range, step, limit } = GRAPHS[name], values = past[name], some = known(values);
  const low = Math.min(range[0], Math.floor(Math.min(...some) / step) * step), high = Math.max(range[1], Math.ceil(Math.max(...some) / step) * step);
  const first = top + 20, last = bottom - 12, height = value => last - (last - first) * (value - low) / (high - low);
  const value = picked === null ? now : values[picked], group = svg("g", { "data-graph": name });
  group.append(
    ...[low, high].flatMap(edge => [
      svg("line", { class: "edge", x1: LEFT, x2: RIGHT, y1: height(edge), y2: height(edge) }),
      svg("text", { x: LEFT - 6, y: height(edge) + 4, "text-anchor": "end" }, number(edge, step < 1 ? 1 : 0))]),
    ...limit ? [svg("line", { class: "limit", x1: LEFT, x2: RIGHT, y1: height(limit), y2: height(limit) })] : [],
    svg("text", { class: "title", x: LEFT, y: top + 12 }, title),
    svg("text", { class: "value", x: RIGHT, y: top + 12, "text-anchor": "end" }, value === null ? "no data" : `${number(value, digits)} ${unit}`),
    svg("path", { class: "line", d: line(values, height) }));
  return group;
}

/** A band that tells when the lamp was connected. */
function band(top) {
  const { online } = past, group = svg("g", { class: "band" }), some = known(online);
  const kind = value => value === null ? "" : value === 1 ? "on" : "lost";
  for (let from = 0, to; from < online.length; from = to) {
    for (to = from + 1; to < online.length && kind(online[to]) === kind(online[from]);) to++;
    if (online[from] === null) continue;
    const width = Math.max(2, column(to) - column(from));
    group.append(svg("rect", { class: kind(online[from]), x: Math.min(column(from), RIGHT - width), y: top + 18, width, height: 10 }));
  }
  const share = picked === null ? some.reduce((sum, value) => sum + value, 0) / some.length : online[picked];
  const percent = share === 1 ? "100" : Math.min(99.9, share * 100).toFixed(1);  // rounding mustn't hide a lost minute
  const text = share === null || !some.length ? "no data" : `${percent} % of the time`;
  group.append(svg("text", { class: "title", x: LEFT, y: top + 12 }, "Connected"),
    svg("text", { class: "value share", x: RIGHT, y: top + 12, "text-anchor": "end" }, text));
  return group;
}

function times() {
  return past.ticks.flatMap(([i, label]) => {
    const x = column(i), room = RIGHT - label.length * 3.7;  // the middle of a label can't be further right
    return [svg("rect", { class: "tick", x, y: HEIGHT - 22, width: 1, height: 5 }),
            ...x - room < 14 ? [svg("text", { class: "time", x: Math.min(x, room), y: HEIGHT - 3, "text-anchor": "middle" }, label)] : []];
  });
}

function cursor() {
  const x = column(picked + .5), middle = Math.max(LEFT, Math.min(RIGHT - 38, x)), group = svg("g", { class: "cursor" });
  group.append(svg("rect", { x: x - 1, y: 16, width: 2, height: HEIGHT - 36 }),
    svg("rect", { class: "tag", x: middle - 38, y: HEIGHT - 17, width: 76, height: 17 }),
    svg("text", { x: middle, y: HEIGHT - 4, "text-anchor": "middle" }, past.labels[picked]));
  return group;
}

function drawGraphs() {
  picture.classList.toggle("picked", picked !== null);
  if (!past) {
    picture.replaceChildren(svg("text", { class: "title", x: LEFT, y: 12 }, "Loading..."));
    return;
  }
  const shown = [["temperature", lamp.online ? lamp.temperature : null]];
  if (!lamp.id.startsWith("cable-")) shown.unshift(["quality", overZigbee() && lamp.online ? lamp.lqi : null]);
  if (lamp.wired || known(past.supply).length) shown.push(["supply", lamp.volts]);
  const each = (HEIGHT - BOTTOM) / shown.length;
  picture.replaceChildren(...shown.map(([name, now], i) => graph(name, now, i * each, (i + 1) * each)), band(HEIGHT - BOTTOM), ...times(),
    ...picked === null ? [] : [cursor()]);
}

// ---

function draw() {
  $("name").textContent = lamp.name;
  $("state").textContent = state();
  $("state").classList.toggle("missing", !lamp.online);
  for (const button of buttons) button.setAttribute("aria-pressed", Number(button.dataset.hours) === hours);
  $("facts").replaceChildren(...facts());
  drawLog();
  drawGraphs();
}

const ask = () => send("lamp", { id: lamp.id, hours });

function startOver() {
  clearTimeout(letGo);
  past = picked = null;
  ask();
}

/** Called with every update of the admin area while the page is open. `counted` is the age of the counters in seconds. */
export function drawLamp(newest, counted) {
  const other = newest.id !== lamp?.id;
  [lamp, since] = [newest, counted];
  if (other) startOver();
  draw();
}

on("lamp", message => {
  if (message.id !== lamp?.id || message.hours !== hours || picked !== null) return;  // somebody was faster
  past = message;
  if (picture.checkVisibility()) draw();
});

function keepUp() {
  if (lamp && picked === null && picture.checkVisibility()) ask();
  setTimeout(keepUp, ASK_EVERY);
}
keepUp();

for (const button of buttons) {
  button.onclick = () => {
    hours = Number(button.dataset.hours);
    startOver();
    draw();
  };
}

function pick(event) {
  if (!past) return;
  event.preventDefault();
  const { clientX } = event.targetTouches?.[0] ?? event, box = picture.getBoundingClientRect();
  const x = (clientX - box.left) * RIGHT / box.width - LEFT, count = past.labels.length;
  picked = Math.max(0, Math.min(count - 1, Math.floor(x * count / WIDTH)));
  clearTimeout(letGo);
  letGo = setTimeout(() => { picked = null; ask(); draw(); }, LET_GO);
  draw();
}

onPress(picture, pick);
picture.addEventListener("touchmove", pick);
picture.addEventListener("mousemove", event => { if (event.buttons) pick(event); });
