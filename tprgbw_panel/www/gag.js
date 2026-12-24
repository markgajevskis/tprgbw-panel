// The checkout gag. It sits on top of the start screen and never takes a tap away from the tiles.

import { on } from "./link.js";
import { element, isOpen, onPress, shorten } from "./stage.js";

const STAY = 12_000;  // without an answer, a popup leaves by itself
const LISTED = 30;    // names that fit into it
const box = document.getElementById("gag");
const sheet = document.getElementById("sheet");
let timer, waiting = false;

function later(milliseconds, action) {
  clearTimeout(timer);
  timer = setTimeout(action, milliseconds);
}

function close() {
  clearTimeout(timer);
  box.hidden = true;
}
export { close as closePopup };

/** One step of a popup. `answers` maps the text of a button to what it does. */
function step(title, text, english, { answers = {}, picture = "adam", extra = "", after = STAY, then = close } = {}) {
  const image = element("img", "");
  image.src = `art/${picture}.svg`;
  image.alt = "";
  const buttons = Object.entries(answers).map(([label, action]) => {
    const button = element("button", "", label);
    button.onclick = action;
    return button;
  });
  box.replaceChildren(element("h2", "", title),
    element("div", "body", image, element("div", "", element("p", "", text), element("small", "", english), extra)),
    element("div", "row", ...buttons));
  box.hidden = false;
  waiting = after === STAY;
  later(after, then);
}

function inspect({ lamps }) {
  const list = element("ul", "");
  const online = lamps.filter(lamp => lamp.online).length, count = `${online} von ${lamps.length} Lampen.`;
  const names = lamps.map(lamp => element("li", lamp.online ? "" : "gone", shorten(lamp.name, 16)));
  if (names.length > LISTED) names.splice(LISTED - 1, Infinity, element("li", "", `+ ${names.length - LISTED + 1} weitere`));
  const tick = i => {
    if (i < names.length) {
      list.append(names[i]);
      later(Math.min(300, 2500 / names.length), () => tick(i + 1));
    } else if (online === lamps.length) {
      step(`${count} Vorbildlich.`, "Einen schönen Tag noch.", `${online} of ${online} lamps. Exemplary. Have a nice day.`,
        { answers: { Weiter: close }, picture: "barbara", extra: list });
    } else {
      step(`${count} Wir müssen reden.`, "Bitte bleiben Sie, wo Sie sind.", `${online} of ${lamps.length} lamps. We need to talk. Please stay where you are.`,
        { answers: { Weiter: close }, picture: "barbara", extra: list });
    }
  };
  step("Kontrolle.", "Bitte warten Sie, Barbara ist gleich bei Ihnen.", "Inspection. Please wait, Barbara will be right with you.",
    { picture: "barbara", extra: list, after: 1800, then: () => tick(0) });
}

function receipt(titles) {
  const line = (left, right = "") => element("p", "", element("span", "", left), element("span", "", right));
  return element("div", "paper", element("b", "", "Lampenladen 40C3"), ...titles.map(title => line(title, "0,00 €")),
    element("hr", ""), line("SUMME", "0,00 €"), line("GEZAHLT MIT: SOCIAL CREDIT"), line("ES BEDIENTE SIE: ADAM"));
}

const POPUPS = {
  angesteuert(message) {
    step("Haben Sie alle Lampen angesteuert?", "Es kann zu einer möglichen Kontrolle kommen.",
      "Did you control all lamps? You may be subject to an inspection.", { answers: {
        Ja: () => step("Danke für Ihre Ehrlichkeit.", "", "Thank you for your honesty.",
          { after: 2200, then: message.control ? () => inspect(message) : close }),
        Nein: () => step("Dann aber zügig.", "", "Then get a move on.", { after: 2200 }),
      } });
  },
  kontrolle: inspect,
  ablagebereich() {
    step("Unerwartete Lampe im Ablagebereich", "Bitte legen Sie die Lampe zurück.",
      "Unexpected lamp in the bagging area. Please put it back.", { answers: { "Lampe zurückgelegt": close } });
  },
  kassenbon(message) {
    step("Möchten Sie den Kassenbon?", "Der Umwelt zuliebe nur auf dem Bildschirm.", "Would you like a receipt? On screen only, to save trees.", { answers: {
      Ja: () => step("Ihr Kassenbon", "", "Your receipt. No returns.",
        { answers: { Danke: close }, extra: receipt(message.receipt) }),
      Nein: close,
    } });
  },
  altersfreigabe() {
    step("Altersfreigabe erforderlich", "Dieser Modus ist freigegeben ab 40C3.", "Age check required. This mode is rated 40C3 and up.", { answers: {
      "Personal rufen": () => step("Personal ist unterwegs", "Bitte haben Sie einen Moment Geduld.", "Staff is on its way. Please be patient.",
        { after: 2000, then: () => step("Sie sehen alt genug aus.", "", "You look old enough.", { after: 2500 }) }),
    } });
  },
};

// Let people see their mode start first, and leave them alone if they are holding its tile to adjust it.
on("gag", message => later(900, () => { if (isOpen("start") && sheet.hidden) POPUPS[message.popup](message); }));

// Any tap elsewhere means: not now. This runs before the tile gets the same tap.
addEventListener("click", event => { if (!box.contains(event.target)) close(); }, true);
onPress(box, () => { if (waiting) later(STAY, close); });
