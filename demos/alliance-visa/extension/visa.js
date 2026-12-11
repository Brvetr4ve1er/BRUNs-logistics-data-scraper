const $ = id => document.getElementById(id);
const data = await (await fetch("family.json")).json();
const form = $("visa");
const controls = Array.from(form.elements).filter(e => e.name);
const titleCase = s => s.charAt(0) + s.slice(1).toLowerCase();
$("familyName").textContent = "Famille " + data.family;
$("ref").textContent = data.case;
for (const person of data.travelers) {
  const b = document.createElement("button");
  b.className = "source";
  const icon = document.createElement("span");
  icon.className = "docicon"; icon.setAttribute("aria-hidden","true");
  const content = document.createElement("span");
  const name = document.createElement("b");
  const number = document.createElement("small");
  name.textContent = titleCase(person.given_names) + " " + titleCase(person.surname);
  number.textContent = person.document_number;
  content.append(name,number); b.append(icon,content);
  b.addEventListener("click", () => {
    $("scan").src = person.scan;
    $("scan").alt = "Passeport fictif de " + name.textContent;
    $("doc").showModal();
  });
  $("sources").append(b);
}
$("close").addEventListener("click", () => $("doc").close());
$("choose").addEventListener("click", async () => {
  try {
    if (!globalThis.chrome?.action?.openPopup) throw new Error();
    await chrome.action.openPopup();
  } catch {
    $("status").textContent = "Ouvrez Alliance Travel dans le menu Extensions de Chrome pour choisir un voyageur.";
  }
});
function count() { $("count").textContent = controls.filter(el => el.value).length + " / " + controls.length; }
form.addEventListener("input", () => {
  count();
  delete form.dataset.traveler;
  $("status").textContent = "Saisie en cours. Vérifiez les informations avant de valider.";
});
form.addEventListener("alliance-filled", () => {
  const person = data.travelers.find(p => p.id === Number(form.dataset.traveler));
  if (person) $("status").textContent = "8 champs remplis pour " + titleCase(person.given_names) + " " + data.family + ". À vérifier.";
  count();
});
form.addEventListener("reset", () => {
  delete form.dataset.traveler;
  queueMicrotask(count);
  $("status").textContent = "Formulaire effacé. Choisissez un autre voyageur.";
});
form.addEventListener("submit", event => {
  event.preventDefault();
  $("status").textContent = "Saisie validée pour " + form.elements.given_names.value + " " + form.elements.surname.value + ". Aucune transmission.";
});
