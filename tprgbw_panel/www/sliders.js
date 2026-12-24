// Sliders that follow a finger. They report their value when it lets go.

const label = input => {
  const number = input.parentElement.querySelector("b");
  if (number) number.textContent = input.value > 0 ? `${input.value} %` : "off";
  input.style.setProperty("--thumb", input.classList.contains("hue") ? hueToColour(+input.value) : "var(--text)");
};

export function slider(input, onSet) {
  // The kiosk's browser may take a moving finger for scrolling, so touches are handled here.
  const follow = event => {
    event.preventDefault();
    const box = input.getBoundingClientRect(), thumb = 40 * box.width / input.offsetWidth;
    const share = (event.targetTouches[0].clientX - box.left - thumb / 2) / (box.width - thumb);
    input.value = +input.min + Math.min(1, Math.max(0, share)) * (input.max - input.min);
    label(input);
  };
  const letGo = () => {
    delete input.dataset.held;
    onSet(+input.value);
  };
  input.addEventListener("touchstart", event => { input.dataset.held = ""; follow(event); }, { passive: false });
  input.addEventListener("touchmove", follow, { passive: false });
  input.addEventListener("touchend", letGo);
  input.addEventListener("touchcancel", letGo);
  input.addEventListener("input", () => { input.dataset.held = ""; label(input); });  // mouse and keyboard
  input.addEventListener("change", letGo);
}

/** Show a value from the app, unless somebody is moving the slider. */
export function setSlider(input, value) {
  if ("held" in input.dataset) return;
  input.value = value;
  label(input);
}

export function hueToColour(hue) {
  const part = shift => {
    const k = (shift + hue / 60) % 6;
    return Math.round(255 * (1 - Math.max(0, Math.min(k, 4 - k, 1)))).toString(16).padStart(2, "0");
  };
  return `#${part(5)}${part(3)}${part(1)}`.toUpperCase();
}

export function colourToHue(colour) {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(colour.slice(i, i + 2), 16));
  const top = Math.max(r, g, b), range = top - Math.min(r, g, b);
  if (!range) return 0;
  const hue = top === r ? (g - b) / range : top === g ? 2 + (b - r) / range : 4 + (r - g) / range;
  return Math.round((hue * 60 + 360) % 360);
}
