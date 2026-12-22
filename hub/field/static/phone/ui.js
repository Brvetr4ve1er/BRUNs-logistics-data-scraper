// The few things every screen needs. A screen is a function that returns
// { title, back, content }; it is called again when the language changes.
import { language, setLanguage, t } from "./strings.js";

const root = document.querySelector("#app");
let render;
let goBack;

/** Create an element: h("p", { class: "note" }, "text", otherElement). */
export function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (value === true) element.setAttribute(name, "");
    else if (value !== false && value != null) element.setAttribute(name, value);
  }
  element.append(...children.flat().filter(child => child != null && child !== false));
  return element;
}

/** Ignores taps until the work of the first one is finished, so nothing is done twice. */
export function button(label, work, look = "") {
  let busy = false;
  const element = h("button", { type: "button", class: look, onclick: async () => {
    if (busy) return;
    busy = true;
    element.setAttribute("aria-busy", "true");
    try {
      await work();
    } finally {
      busy = false;
      element.removeAttribute("aria-busy");
    }
  } }, label);
  return element;
}

export const notice = (look, ...children) => h("div", { class: `notice ${look}` }, ...children);

/** A line for what went wrong; screen readers speak it at once. Fill it with say(). */
export const alertLine = () => h("p", { class: "alert", role: "alert" });

/** Shows a text that follows when the user changes the language. */
export function say(element, key = "") {
  element.dataset.text = key;
  element.textContent = key && t(key);
}

export function show(screen) {
  render = screen;
  draw();
}

function draw() {
  const { title, back, content, look = "" } = render();
  goBack = back;
  // One extra history entry makes the phone's own back button step back here instead of closing the app.
  if (back && !history.state?.inside) history.pushState({ inside: true }, "");
  const { lang, dir } = language();
  Object.assign(document.documentElement, { lang, dir });
  document.title = title;
  const heading = h("h1", { tabindex: "-1" }, title);
  root.className = look;
  root.replaceChildren(
    h("header", {},
      back && h("button", { type: "button", class: "back", onclick: back }, t("back")),
      heading,
      h("button", { type: "button", class: "language", lang: lang === "fr" ? "ar" : "fr", onclick: () => {
        setLanguage(lang === "fr" ? "ar" : "fr");
        draw();
      } }, t("otherLanguage"))),
    h("main", {}, ...content));
  for (const element of root.querySelectorAll("[data-text]")) say(element, element.dataset.text);
  scrollTo(0, 0);
  heading.focus({ preventScroll: true });
}

addEventListener("popstate", () => {
  if (!location.hash) goBack?.(); // a registration link also lands here, see app.js
});

export function date(milliseconds) {
  return new Intl.DateTimeFormat(language().lang === "ar" ? "ar-DZ" : "fr-DZ",
    { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(milliseconds);
}

/** "Passport · B… · page 1 of 2 · 22 Dec, 10:32". Never the whole family name; see store.js. */
export function describe({ docType, initial, page, pageCount, capturedAt }) {
  return [t(docType), initial && `${initial}…`, page && pageCount > 1 && t("pageOf", { page, count: pageCount }),
    date(capturedAt)].filter(Boolean).join(" · ");
}
