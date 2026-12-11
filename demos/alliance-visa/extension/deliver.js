// One explicit field map for this training form. Messages carry a specimen ID only.
(() => {
  if (!globalThis.chrome?.runtime?.id) return;
  const fields = ["surname", "given_names", "dob", "sex", "nationality", "document_number", "issuing_country", "expiry_date"];
  const packaged = location.href.split(/[?#]/)[0] === chrome.runtime.getURL("visa.html");
  const loopback = location.protocol === "http:" && location.hostname === "127.0.0.1" && location.pathname === "/alliance-visa/visa.html";
  if (!packaged && !loopback) return;
  const tab = packaged ? chrome.tabs.getCurrent() : null;
  async function fill(message) {
    const form = document.querySelector('form[data-alliance-demo="1"]');
    if (!form) throw new Error("Formulaire de démonstration introuvable.");
    const data = await (await fetch(chrome.runtime.getURL("family.json"))).json();
    const person = data.travelers.find(item => item.id === message.personId);
    if (!person) throw new Error("Voyageur introuvable.");
    const controls = fields.map(field => form.elements.namedItem(field));
    for (const [index, input] of controls.entries()) {
      const value = person[fields[index]];
      if (!input || !value || input.disabled || input.readOnly ||
          (input.tagName === "SELECT" && !Array.from(input.options).some(option => option.value === value))) {
        throw new Error("La structure du formulaire a changé. Vérifiez les champs.");
      }
    }
    controls.forEach((input, index) => {
      input.value = person[fields[index]];
      input.dispatchEvent(new Event("input", {bubbles:true}));
      input.dispatchEvent(new Event("change", {bubbles:true}));
    });
    form.dataset.traveler = String(person.id);
    form.dispatchEvent(new Event("alliance-filled", {bubbles:true}));
    return {ok:true, count:fields.length};
  }
  function listen(tabId) {
    chrome.runtime.onMessage.addListener((message, sender, reply) => {
      if (sender.id !== chrome.runtime.id || message?.kind !== "alliance-fill" ||
          (packaged && message.targetTab !== tabId)) return;
      fill(message).then(reply, e => reply({ok:false, error:e.message}));
      return true;
    });
  }
  if (packaged) tab.then(t => listen(t.id)); else listen(null);
})();
