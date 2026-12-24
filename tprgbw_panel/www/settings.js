// The controls for the settings of one mode. The admin area and the tiles that people hold both use them.

import { send } from "./link.js";
import { colourToHue, hueToColour, setSlider, slider } from "./sliders.js";

/** Whether there is anything to set. */
export const editable = mode => mode.channel !== "off";

/** Put the controls into `box`. Returns the function that shows a mode and its settings in them. */
export function settingsControls(box) {
  box.append(document.getElementById("controls").content.cloneNode(true));
  const [brightness, extra, hue, speed] = [".brightness", ".extra", ".hue", ".speed"].map(name => box.querySelector(name));
  const steps = [...speed.querySelectorAll("button")];
  let shown;

  const change = fields => send("settings", { mode: shown.id, ...fields });
  slider(brightness, value => change({ brightness: value }));
  slider(extra, value => change({ extra: value }));  // the LEDs that the mode doesn't use by itself
  slider(hue, value => change({ colour: hueToColour(value) }));
  for (const button of steps) button.onclick = () => change({ step: +button.dataset.step });

  return (mode, settings) => {
    shown = mode;
    brightness.parentElement.hidden = !editable(mode);
    setSlider(brightness, settings.brightness);
    extra.parentElement.hidden = !editable(mode);
    box.querySelector(".extra-name").textContent = mode.channel === "white" ? "RGB" : "White";
    box.querySelector(".power").hidden = mode.channel !== "white";
    setSlider(extra, settings.extra);
    hue.parentElement.hidden = !mode.has_colour;
    setSlider(hue, colourToHue(settings.colour));
    speed.hidden = !settings.step;
    for (const button of steps) button.setAttribute("aria-pressed", +button.dataset.step === settings.step);
  };
}
