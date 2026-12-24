// The RADIO tab: the noise on the Zigbee channels, and how well each lamp gets through.

import { ago, row, signal, strength } from "./rows.js";
import { svg } from "./stage.js";

const FIRST = 11, LEFT = 46, SLOT = 23, BAR = 17, TOP = 22, BOTTOM = 196;
const VERDICTS = { quiet: ["is quiet", "is mostly quiet"], some: ["has some noise", "has some noise"], loud: ["is loud", "is mostly loud"] };
const $ = id => document.getElementById(id);
const height = percent => (BOTTOM - TOP) * percent / 100;

let chosen = null;  // the channel somebody has tapped
let newest;         // what was drawn last
let shown = "";

/** The zones quiet, some and loud, named on the line where they begin. */
function zones([some, loud]) {
  return [["quiet", 0], ["some", some], ["loud", loud]].flatMap(([name, from]) => {
    const y = BOTTOM - height(from);
    return [svg("line", { x1: 0, x2: LEFT + 16 * SLOT, y1: y, y2: y, class: from ? "limit" : "" }),
            svg("text", { x: 0, y: y - 5 }, name)];
  });
}

/** `withLamps` is given for the network's own channel, where the lamps' messages count as well. */
function channel(number, percent, average, withLamps, [some, loud]) {
  const x = LEFT + (number - FIRST) * SLOT, middle = x + SLOT / 2, left = x + (SLOT - BAR) / 2;
  const own = withLamps !== null, kind = !own ? "" : percent < some ? "own" : percent < loud ? "own some" : "own loud";
  const group = svg("g", { class: `channel ${kind} ${number === chosen ? "chosen" : ""}`, "data-channel": number });
  group.append(
    svg("rect", { class: "now", x: left, y: BOTTOM - height(percent), width: BAR, height: height(percent) }),
    svg("rect", { class: "average", x: left - 1, y: BOTTOM - height(average) - 1, width: BAR + 2, height: 2 }),
    svg("rect", { class: "tag", x: x + 1, y: BOTTOM + 6, width: SLOT - 2, height: 20 }),
    svg("text", { class: "number", x: middle, y: BOTTOM + 20, "text-anchor": "middle" }, number));
  if (withLamps > percent) {
    group.prepend(svg("rect", { class: "lamps", x: left + 1, y: BOTTOM - height(withLamps) + 1, width: BAR - 2, height: height(withLamps - percent) }));
  }
  if (own) group.append(svg("text", { class: "value", x: middle, y: BOTTOM - height(Math.max(withLamps, average)) - 7, "text-anchor": "middle" }, `${withLamps} %`));
  group.append(svg("rect", { class: "hit", x, y: 0, width: SLOT, height: BOTTOM + 28 }));
  group.onclick = () => { chosen = chosen === number ? null : number; drawRadio(...newest); };
  return group;
}

function title({ channel, scans, verdict }) {
  if (!channel) return "Noise";
  return verdict ? `Channel ${channel} ${VERDICTS[verdict][scans > 1 ? 1 : 0]}` : `Channel ${channel}`;
}

const VERDICT_TEXTS = { quiet: "", some: "Zigbee copes with that.", loud: "No other channel is clearly better." };

function text({ noise, average, highest, scanning, failed, verdict, better, ...radio }) {
  if (scanning) return "Listening to all channels. Over Zigbee, the lamps hold still for some seconds.";
  if (failed) return "The last scan brought no values. Some sticks can't measure noise.";
  if (!noise) return "The noise hasn't been measured yet. A scan takes some seconds.";
  if (chosen) {
    const [now, usual, most] = [noise, average, highest].map(values => values[chosen - FIRST]);
    if (chosen === radio.channel && radio.with_lamps > now) {
      return `Channel ${chosen}: ${radio.with_lamps} % now, with the messages of your own lamps. Without them about ${now} % now and ${usual} % on average.`;
    }
    return `Channel ${chosen}: ${now} % now, ${usual} % on average, ${most} % at most.`;
  }
  const advice = better ? `Channel ${better} is clearly better. Home Assistant can change it, but may lose a lamp.`
    : VERDICT_TEXTS[verdict] ?? "";
  return `Measured ${ago(radio.ago)} ago. ${advice}`;
}

export function drawRadio(radio, stickFree) {
  newest = [radio, stickFree];
  const { noise, average, scans, wait, scanning, limits } = radio;
  $("radio-title").textContent = title(radio);
  $("radio-text").textContent = text(radio);
  $("scan-noise").disabled = scanning || wait > 0 || !stickFree;
  $("scan-noise").textContent = scanning ? "Scanning" : wait > 0 ? `Scan (${wait} s)` : "Scan";
  $("noise-key").hidden = !noise;
  $("average-key").hidden = scans < 2;
  $("lamps-key").hidden = !(radio.with_lamps > noise?.[radio.channel - FIRST]);
  const now = JSON.stringify([noise, average, scans < 2, radio.with_lamps, radio.channel, chosen]);
  if (now !== shown) {  // don't replace a bar under somebody's finger
    shown = now;
    $("noise").classList.toggle("first", scans < 2);
    $("noise").replaceChildren(...zones(limits), ...(noise ?? []).map((percent, i) =>
      channel(FIRST + i, percent, average[i], FIRST + i === radio.channel ? radio.with_lamps : null, limits)));
  }
  $("radio-since").textContent = `counted for ${ago(radio.since)}`;
  $("radio-lamps").replaceChildren(...radio.lamps.map(lamp => row(lamp, 12, [
    ...(lamp.online ? [signal(lamp.lqi), ["strength", strength(lamp)]]
      : [["strength", "OFFLINE"]]),
    ["count", lamp.dropouts], ["count", lamp.failed_updates]])));
}
