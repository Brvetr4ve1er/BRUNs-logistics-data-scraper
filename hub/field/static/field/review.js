// Checking a document quickly. Without this file every step still works, one page load at a time.
const root = document.querySelector("[data-review]");
const live = document.querySelector("#live");
const viewer = startViewer(root.querySelector("[data-viewer]"));

// ─── The photo ──────────────────────────────────────────────────────────────

function startViewer(el) {
  const frame = el.querySelector(".frame");
  const sheets = [...el.querySelectorAll(".sheet")];
  const mark = Object.assign(document.createElement("div"), { className: "mark" });
  const view = { page: 1, zoom: 1, turn: 0, x: 0, y: 0 };
  if (!sheets.length) return { pick() {}, crop() {}, act() {}, turnPage() {} };
  el.classList.add("live");
  el.querySelector(".viewer-bar").hidden = false;

  const photo = (page) => sheets[page - 1]?.querySelector("img");
  const sideways = () => view.turn % 180 !== 0;

  function scale(img) {
    const [w, h] = sideways() ? [img.naturalHeight, img.naturalWidth] : [img.naturalWidth, img.naturalHeight];
    return { w, h, by: Math.min(frame.clientWidth / w, frame.clientHeight / h) * view.zoom };
  }

  function draw() {
    sheets.forEach((sheet, i) => { sheet.hidden = i + 1 !== view.page; });
    for (const button of el.querySelectorAll("button[data-page]")) {
      button.setAttribute("aria-pressed", Number(button.dataset.page) === view.page);
    }
    const img = photo(view.page);
    if (!img?.naturalWidth) return;
    const { w, h, by } = scale(img);
    const reach = (size, room) => Math.max(0, (size * by - room) / 2 + 40 * (view.zoom > 1));
    view.x = Math.min(Math.max(view.x, -reach(w, frame.clientWidth)), reach(w, frame.clientWidth));
    view.y = Math.min(Math.max(view.y, -reach(h, frame.clientHeight)), reach(h, frame.clientHeight));
    const { style, classList } = sheets[view.page - 1];
    style.width = `${img.naturalWidth}px`;
    style.height = `${img.naturalHeight}px`;
    style.transform = `translate(-50%, -50%) translate(${view.x}px, ${view.y}px) rotate(${view.turn}deg) scale(${by})`;
    style.setProperty("--k", 1 / by);
    classList.add("placed");
  }

  function zoom(factor, px = 0, py = 0) {
    const next = Math.min(Math.max(view.zoom * factor, 1), 12);
    const by = next / view.zoom;
    view.zoom = next;
    view.x = px - (px - view.x) * by;
    view.y = py - (py - view.y) * by;
    draw();
  }

  function pick(page, box) {
    mark.remove();
    if (page && sheets[page - 1]) view.page = page;
    const img = photo(view.page);
    if (box && img) {
      const [x0, y0, x1, y1] = box;
      const pad = 0.006;
      mark.style.left = `${(x0 - pad) * 100}%`;
      mark.style.top = `${(y0 - pad) * 100}%`;
      mark.style.width = `${(x1 - x0 + 2 * pad) * 100}%`;
      mark.style.height = `${(y1 - y0 + 2 * pad) * 100}%`;
      sheets[view.page - 1].append(mark);
      if (view.zoom > 1 && img.naturalWidth) {  // bring it into view
        const { by } = scale(img);
        const dx = ((x0 + x1) / 2 - 0.5) * img.naturalWidth * by;
        const dy = ((y0 + y1) / 2 - 0.5) * img.naturalHeight * by;
        const angle = (view.turn * Math.PI) / 180;
        view.x = -(dx * Math.cos(angle) - dy * Math.sin(angle));
        view.y = -(dx * Math.sin(angle) + dy * Math.cos(angle));
      }
    }
    draw();
  }

  /** Draw the part of the photo a value came from, large, turned the way the photo is turned. */
  function crop(canvas, page, [x0, y0, x1, y1]) {
    const img = photo(page);
    if (!img?.naturalWidth) return false;
    const padX = (x1 - x0) * 0.04 + 0.01, padY = (y1 - y0) * 0.3 + 0.004;
    const left = Math.max(0, x0 - padX) * img.naturalWidth, right = Math.min(1, x1 + padX) * img.naturalWidth;
    const top = Math.max(0, y0 - padY) * img.naturalHeight, bottom = Math.min(1, y1 + padY) * img.naturalHeight;
    const [w, h] = [right - left, bottom - top];
    const [shownW, shownH] = sideways() ? [h, w] : [w, h];
    const room = canvas.parentElement.querySelector(".entry").clientWidth;
    const by = Math.min(room / shownW, 64 / shownH, 3);
    const dots = window.devicePixelRatio || 1;
    canvas.width = Math.round(shownW * by * dots);
    canvas.height = Math.round(shownH * by * dots);
    canvas.style.width = `${shownW * by}px`;
    const pen = canvas.getContext("2d");
    pen.imageSmoothingQuality = "high";
    pen.translate(canvas.width / 2, canvas.height / 2);
    pen.rotate((view.turn * Math.PI) / 180);
    pen.scale(by * dots, by * dots);
    pen.drawImage(img, left, top, w, h, -w / 2, -h / 2, w, h);
    return true;
  }

  const actions = {
    in: () => zoom(1.5),
    out: () => zoom(1 / 1.5),
    fit: () => { Object.assign(view, { zoom: 1, x: 0, y: 0 }); draw(); },
    turn: () => { Object.assign(view, { turn: view.turn + 90, x: 0, y: 0 }); draw(); showStrip(); },
  };
  function turnPage(step) {
    const next = view.page + step;
    if (next < 1 || next > sheets.length) return;
    view.page = next;
    draw();
  }

  el.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button?.dataset.page) turnPage(Number(button.dataset.page) - view.page);
    else if (button?.dataset.do) actions[button.dataset.do]();
  });
  frame.addEventListener("wheel", (event) => {
    event.preventDefault();
    const at = frame.getBoundingClientRect();
    zoom(Math.exp(-event.deltaY * 0.0015), event.clientX - at.left - at.width / 2, event.clientY - at.top - at.height / 2);
  }, { passive: false });
  frame.addEventListener("pointerdown", (event) => {
    event.preventDefault();  // keep the cursor in the field being checked
    frame.setPointerCapture(event.pointerId);
  });
  frame.addEventListener("pointermove", (event) => {
    if (!frame.hasPointerCapture(event.pointerId)) return;
    view.x += event.movementX;
    view.y += event.movementY;
    draw();
  });
  frame.addEventListener("dblclick", () => (view.zoom > 1 ? actions.fit() : zoom(2.5)));
  for (const sheet of sheets) {
    const img = sheet.querySelector("img");
    img?.addEventListener("load", () => { draw(); showStrip(); });
    img?.addEventListener("error", () => {
      img.replaceWith(Object.assign(document.createElement("p"), {
        className: "no-photo", textContent: "This photo is missing or cannot be opened." }));
      sheet.classList.remove("placed");
      draw();
    });
  }
  new ResizeObserver(draw).observe(frame);
  draw();
  return { pick, crop, act: (name) => actions[name](), turnPage };
}

// ─── The fields ─────────────────────────────────────────────────────────────

const rowOf = (element) => element?.closest?.(".field");
const inputOf = (row) => row.querySelector("input[name=value]");
const boxOf = (row) => (row?.dataset.box ? JSON.parse(row.dataset.box) : null);

function showStrip() {
  root.querySelector(".strip")?.remove();
  const row = rowOf(document.activeElement);
  const box = boxOf(row);
  if (!box) return;
  const strip = Object.assign(document.createElement("canvas"), { className: "strip", ariaHidden: "true" });
  row.querySelector(".entry").before(strip);
  if (!viewer.crop(strip, Number(row.dataset.page), box)) strip.remove();
}

function showSource(row) {
  viewer.pick(Number(row.dataset.page) || 0, boxOf(row));
  showStrip();
}

root.addEventListener("focusin", (event) => {
  const row = rowOf(event.target);
  if (row) showSource(row);
});

root.addEventListener("input", (event) => {
  const row = rowOf(event.target);
  row?.classList.toggle("dirty", event.target.value !== event.target.defaultValue);
});

function go(row) {
  const input = inputOf(row);
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

root.addEventListener("keydown", (event) => {
  if (event.altKey) {
    const action = { r: "turn", "+": "in", "=": "in", "-": "out", 0: "fit" }[event.key.toLowerCase()];
    if (action) { event.preventDefault(); viewer.act(action); }
    return;
  }
  const row = rowOf(event.target);
  if (!row || event.target.name !== "value") return;
  const rows = [...root.querySelectorAll(".field")];
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (step) {
    const next = rows[rows.indexOf(row) + step];
    if (next) go(next);
  } else if (event.key === "Escape") {
    event.target.value = event.target.defaultValue;
    row.classList.remove("dirty");
  } else if (event.key === "PageDown" || event.key === "PageUp") {
    viewer.turnPage(event.key === "PageDown" ? 1 : -1);
  } else if (!(event.key === "Enter" && event.repeat)) {
    return;  // holding Enter down must not confirm field after field
  }
  event.preventDefault();
});

root.addEventListener("submit", async (event) => {
  const row = rowOf(event.target);
  if (!row) return;
  event.preventDefault();
  if (row.dataset.busy) return;
  row.dataset.busy = "yes";
  const form = event.target;
  let answer, text;
  try {
    answer = await fetch(form.action, { method: "POST", body: new FormData(form), headers: { "X-Partial": "1" } });
    text = await answer.text();
  } catch {
    delete row.dataset.busy;
    row.querySelector(".badge").textContent = "Not saved: the hub did not answer. Press Enter to try again.";
    return;
  }
  const fresh = new DOMParser().parseFromString(text, "text/html");
  const saved = fresh.querySelector(`.field#${row.id}`);
  if (answer.redirected || !saved) {  // signed out, or no longer open for checking
    row.classList.remove("dirty");
    location.reload();
    return;
  }
  row.replaceWith(saved);
  const open = [...document.querySelectorAll(".decision details")].map((d) => d.open);
  for (const part of [".doc-head", "#decision"]) document.querySelector(part).replaceWith(fresh.querySelector(part));
  document.querySelectorAll(".decision details").forEach((d, i) => { d.open = open[i]; });
  if (!answer.ok) {
    live.textContent = saved.querySelector(".error-text").textContent;
    go(saved);
    return;
  }
  const rows = [...root.querySelectorAll(".field")];
  const place = rows.indexOf(saved);
  const next = [...rows.slice(place + 1), ...rows.slice(0, place)].find((r) => r.matches(".check, .missing"));
  live.textContent = document.querySelector(".left").textContent;
  if (next) go(next);
  else document.querySelector("[data-approve]")?.focus();
});

window.addEventListener("beforeunload", (event) => {
  if (root.querySelector(".field.dirty")) event.preventDefault();
});

const first = root.querySelector(".field input[autofocus]");
if (first && first === document.activeElement) showSource(rowOf(first));  // the browser focused it before this file ran
else if (first && document.activeElement === document.body) go(rowOf(first));
