// The noise over time as a map: a row for every channel, a column for every quarter of an hour or hour.

import { on, send } from "./link.js";
import { onPress } from "./stage.js";

const FIRST = 11, CHANNELS = 16, LEFT = 30, WIDTH = 672, ROW = 17, BOTTOM = CHANNELS * ROW, SCALE = LEFT + WIDTH + 14;
// Percent, then red, green and blue. One hue, the noisier the brighter, and the darkest one still differs from no scan.
const SHADES = [[0, 20, 38, 14], [25, 44, 70, 36], [50, 79, 122, 56], [75, 130, 189, 90], [100, 227, 245, 216]];
const canvas = document.getElementById("history"), pen = canvas.getContext("2d");
const text = document.getElementById("history-text");
const buttons = [...document.querySelectorAll("#tab-history [data-days]")];

let days = 1;
let log = null;     // the table that was asked for last
let asked = "";     // after which scan, in which quarter of an hour, and for how many days
let own = null;     // the network's channel
let picked = null;  // the field under the finger

function shade(percent) {
  const upper = SHADES.find(([at]) => at >= percent) ?? SHADES.at(-1), lower = SHADES.findLast(([at]) => at <= percent);
  const share = upper === lower ? 0 : (percent - lower[0]) / (upper[0] - lower[0]);
  return `rgb(${[1, 2, 3].map(i => Math.round(lower[i] + share * (upper[i] - lower[i]))).join()})`;
}

const colour = name => getComputedStyle(canvas).getPropertyValue(name);

function write(words, x, y, align, ink = "--text") {
  pen.fillStyle = colour(ink);
  pen.textAlign = align;
  pen.fillText(words, x, y);
}

function draw() {
  pen.fillStyle = colour("--dark");
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.font = "12px Hack, monospace";
  for (let i = 0; i < CHANNELS; i++) {
    const mine = FIRST + i === own;
    pen.fillStyle = colour("--green");
    if (mine) pen.fillRect(0, i * ROW, LEFT - 5, ROW - 2);
    write(FIRST + i, 5, i * ROW + 12, "left", mine ? "--dark" : "--text");
  }
  for (let y = 0; y < BOTTOM - 2; y++) {
    pen.fillStyle = shade(100 - 100 * y / (BOTTOM - 3));
    pen.fillRect(SCALE, y, 12, 1);
  }
  for (const percent of [100, 75, 40, 0]) {
    write(`${percent}${percent === 100 ? " %" : ""}`, SCALE + 18, Math.min(BOTTOM - 2, Math.max(10, (BOTTOM - 3) * (1 - percent / 100) + 4)), "left");
  }
  if (!log) return;
  const width = WIDTH / log.columns.length;
  log.columns.forEach((values, column) => values?.forEach((percent, i) => {
    pen.fillStyle = shade(percent);
    pen.fillRect(LEFT + column * width, i * ROW, width, ROW - 2);
  }));
  for (const [column, label] of log.ticks) {
    const x = LEFT + column * width;
    pen.fillStyle = colour("--soft");
    pen.fillRect(x, BOTTOM, 1, 5);
    write(label, Math.max(LEFT + 18, Math.min(LEFT + WIDTH - 18, x)), BOTTOM + 18, "center");
  }
  if (picked) {
    pen.strokeStyle = colour("--yellow");
    pen.lineWidth = 2;
    pen.strokeRect(LEFT + picked.column * width - 2, picked.row * ROW - 1, width + 4, ROW);
  }
}

function explain() {
  if (!log) text.textContent = "Loading...";
  else if (picked) {
    const percent = log.columns[picked.column]?.[picked.row], from = log.labels[picked.column];
    const hour = String((Number(from.slice(4, 6)) + 1) % 24).padStart(2, "0");
    text.textContent = `Channel ${FIRST + picked.row}, ${from}${days === 1 ? "" : ` to ${hour}${from.slice(6)}`}: `
      + (percent === undefined ? "no scan" : `${percent} %${days === 1 ? "" : " on average"}`);
  } else if (!log.columns.some(Boolean)) text.textContent = "Nothing recorded yet. The panel measures every quarter of an hour.";
  else text.textContent = `Bright means noisy. ${own ? `On channel ${own} your own lamps count, too. ` : ""}Slide a finger over the map to read values.`;
}

function show() {
  for (const button of buttons) button.setAttribute("aria-pressed", Number(button.dataset.days) === days);
  draw();
  explain();
}

/** Called with every update of the admin area while the map is open. */
export function drawHistory(radio) {
  own = radio.channel;
  const now = `${radio.at} ${Math.floor(Date.now() / 900_000)} ${days}`;
  if (asked !== now) {
    asked = now;
    send("noise_log", { days });
  }
  show();
}

on("noise_log", message => {
  if (message.days !== days) return;  // somebody was faster
  log = message;
  picked = null;
  show();
});
on("link", connected => { if (!connected) asked = ""; });  // the answer may be lost

for (const button of buttons) {
  button.onclick = () => {
    days = Number(button.dataset.days);
    log = picked = null;
    asked = asked.replace(/\d+$/, days);
    send("noise_log", { days });
    show();
  };
}

function pick(event) {
  if (!log) return;
  event.preventDefault();
  const { clientX, clientY } = event.targetTouches?.[0] ?? event, box = canvas.getBoundingClientRect();
  const x = (clientX - box.left) * canvas.width / box.width - LEFT, y = (clientY - box.top) * canvas.height / box.height;
  picked = {
    column: Math.max(0, Math.min(log.columns.length - 1, Math.floor(x * log.columns.length / WIDTH))),
    row: Math.max(0, Math.min(CHANNELS - 1, Math.floor(y / ROW))),
  };
  show();
}

onPress(canvas, pick);
canvas.addEventListener("touchmove", pick);
canvas.addEventListener("mousemove", event => { if (event.buttons) pick(event); });
