const $ = id => document.getElementById(id);
const family = await (await fetch("family.json")).json();
let selected = null;
const target = (await chrome.tabs.query({active:true, currentWindow:true}))[0];
const dateFr = value => value.split("-").reverse().join("/");
const normalized = value => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
$("caseRef").textContent = "Famille " + family.family + "  /  " + family.case;

function renderPeople() {
  const query = normalized($("search").value);
  const matches = family.travelers.filter(p => normalized([p.given_names,p.surname,p.document_number].join(" ")).includes(query));
  if (!matches.some(p => p.id === selected?.id)) selected = null;
  $("people").replaceChildren();
  for (const p of matches) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "person";
    row.setAttribute("aria-pressed", String(p.id === selected?.id));
    const initials = document.createElement("span");
    initials.className = "avatar";
    initials.textContent = p.given_names[0] + p.surname[0];
    const name = document.createElement("b");
    name.textContent = p.given_names + " " + p.surname;
    const number = document.createElement("small");
    number.textContent = p.document_number;
    name.append(number);
    row.append(initials, name);
    row.addEventListener("click", () => {
      selected = p;
      $("feedback").textContent = "";
      renderPeople();
      $("people").querySelector('[aria-pressed="true"]').focus();
    });
    $("people").append(row);
  }
  $("empty").hidden = matches.length > 0;
  $("preview").hidden = !selected;
  $("fill").disabled = !selected;
  $("summary").replaceChildren();
  if (selected) {
    const rows = [["Naissance",dateFr(selected.dob)],["Sexe · nationalité",selected.sex+" · "+selected.nationality],
      ["Passeport",selected.document_number],["Expiration",dateFr(selected.expiry_date)],["Pays émetteur",selected.issuing_country]];
    for (const [label,value] of rows) {
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = value;
      $("summary").append(dt,dd);
    }
  }
}
$("search").addEventListener("input", () => { $("feedback").textContent = ""; renderPeople(); });
$("open").addEventListener("click", () => chrome.runtime.openOptionsPage());
$("fill").addEventListener("click", async () => {
  if (!selected || !target?.id) return;
  const person = selected;
  const message = {kind:"alliance-fill", targetTab:target.id, personId:person.id};
  $("fill").disabled = true;
  try {
    // A loopback web tab receives a targeted content-script message. Packaged
    // extension tabs receive runtime messages filtered by their own tab ID.
    let response;
    try { response = await chrome.tabs.sendMessage(target.id, message); } catch {}
    if (!response) response = await chrome.runtime.sendMessage(message);
    if (!response?.ok) throw new Error(response?.error || "Ouvrez le formulaire de démonstration puis réessayez.");
    $("feedback").textContent = response.count + " champs remplis pour " + person.given_names + ".";
  } catch (error) {
    $("feedback").textContent = error.message.includes("Receiving end") || error.message.includes("port closed") ?
      "Activez le formulaire de démonstration puis réessayez." : error.message;
  } finally { $("fill").disabled = !selected; }
});
renderPeople();
