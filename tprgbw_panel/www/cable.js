// The CABLE tab: which way the panel takes to the lamps, and which lamps answer on the RS485 cable.

import { send } from "./link.js";
import { degrees, row } from "./rows.js";

const $ = id => document.getElementById(id);
const buttons = [...document.querySelectorAll("#ways button")];
const lamps = count => `${count} ${count === 1 ? "lamp" : "lamps"}`;
const LOSSY = 5;  // percent. A single message can always get lost

function text({ adapter, searched, unclear, noisy, stick_unknown, lamps }) {
  if (!adapter) return stick_unknown ? "Waiting for Home Assistant to say which port the Zigbee stick uses." : "No RS485 adapter found.";
  if (noisy) return "Only noise on the cable. Check A, B, the ground wire and the adapter.";
  if (unclear.length) return `Can't read the answers from address ${unclear[0]}. Check its plug, then look for a second lamp with this address.`;
  if (lamps.length) return `Adapter: ${adapter}`;
  return `Adapter: ${adapter}. ${searched ? "No lamp answers." : "Looking for lamps..."}`;
}

export function drawCable(cable) {
  for (const button of buttons) button.setAttribute("aria-pressed", button.dataset.way === cable.wanted);
  const wired = cable.active === "cable";
  const [here, there] = wired ? [cable.on_cable, cable.over_zigbee] : [cable.over_zigbee, cable.on_cable];
  const instead = here && !there && ![cable.active, "auto"].includes(cable.wanted);  // the chosen way reaches nobody
  $("way-text").textContent = `${wired ? "The cable" : "Zigbee"} is in use`
    + (here ? ` and reaches ${lamps(here)}` : ", but it reaches no lamp")
    + (instead ? `, because ${wired ? "Zigbee" : "the cable"} reaches none.` : `. ${wired ? "Zigbee" : "The cable"} reaches ${there || "none"}.`);
  $("way-text").classList.toggle("missing", !here);

  const known = cable.lamps.length;
  $("cable-title").textContent = known ? `On the cable ${cable.on_cable} / ${known}` : "Set up the cable";
  $("cable-text").textContent = text(cable);
  $("cable-text").classList.toggle("missing", cable.unclear.length > 0);
  $("cable-steps").hidden = known > 0;
  $("cable-lamps").hidden = !known;
  const volts = value => value === null ? "" : `${value.toFixed(1)} V`;
  $("cable-lamps").replaceChildren(...cable.lamps.map(lamp => row({ name: `Lamp ${lamp.address}`, online: lamp.online }, 13,
    lamp.online ? [["warmth", degrees(lamp.temperature)], ["volts", volts(lamp.volts)],
                   lamp.lost >= LOSSY ? ["lost", `${lamp.lost} % lost`] : ["lowest", lamp.lowest === null ? "" : `min ${volts(lamp.lowest)}`],
                   ["version", lamp.firmware === null ? "" : `v${lamp.firmware}`]]
      : [["gone", "OFFLINE"]])));
}

for (const button of buttons) button.onclick = () => send("way", { way: button.dataset.way });
