// From the phone's camera to an approved person, with nothing replaced except the paper itself:
// the document is made up, and a fake camera looks at it. From the hub folder:
//     node --test --test-reporter=spec tests/e2e/whole-path.test.js
const assert = require("node:assert/strict");
const path = require("node:path");
const { after, before, test } = require("node:test");
const hub = require("./hub.js");

const PASSWORD = "correct horse battery staple";
const say = (page, name) => page.getByRole("button", { name, exact: true });
const shot = (page, name) => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `${name}.png`) });

before(async () => {
  await hub.setUp();
  hub.inHub(`
from field.models import User
User.objects.create_user("nadia", password="${PASSWORD}", role="reviewer")
result = None`);
});
after(hub.tearDown);

test("a passport photographed on a phone becomes an approved person", async () => {
  hub.specimen("passport", `s.photo(s.passport(s.YACINE), "turned 3")`);
  const phone = await hub.phone({ name: "passport" });
  await phone.goto(hub.enrolLink().link);
  await say(phone, "Enregistrer ce téléphone").click();
  await phone.getByText("enregistré pour amine").waitFor();
  await say(phone, "Photographier un document").click();
  await phone.getByText("Passeport", { exact: true }).click();
  await phone.getByLabel("Nom de famille").fill("Benspecimen");
  await say(phone, "Ouvrir l’appareil photo").click();
  await phone.locator(".camera .primary:enabled").click();
  await phone.locator(".check .pair button").last().click();
  await phone.getByText("Tout est arrivé au bureau").waitFor();

  hub.work();

  const office = await hub.office();
  await office.goto(`${hub.url()}/`);
  await office.getByLabel(/name/i).fill("nadia");
  await office.getByLabel(/password/i).fill(PASSWORD);
  await office.keyboard.press("Enter");
  await office.getByText("Check the next document").click();
  await office.locator(".field").first().waitFor();
  const read = await office.locator(".field").evaluateAll(rows => Object.fromEntries(rows.map(row =>
    [row.id.slice(2), [row.querySelector("input[name=value]").value, row.classList.contains("proven")]])));
  await shot(office, "whole-path-review");
  assert.deepEqual(read, { // true: proven by a check digit and by the print, so nobody has to confirm it
    surname: ["BENSPECIMEN", false], given_names: ["YACINE TESTI", false], document_number: ["209876543", true],
    nationality: ["DZA", false], dob: ["15/03/1985", true], sex: ["M", false], expiry_date: ["01/06/2031", true],
    place_of_birth: ["EXEMPLEVILLE", false], issue_date: ["02/06/2021", false], national_number: ["", false] });

  // What the reader could not prove needs a person, who presses Enter for each.
  const open = office.locator(".field.check, .field.missing");
  for (let left = await open.count(); left; left--) {
    await office.keyboard.press("Enter");
    await office.waitForFunction(n => document.querySelectorAll(".field.check, .field.missing").length === n, left - 1);
  }
  await office.getByRole("link", { name: "Approve", exact: true }).click();
  await shot(office, "whole-path-approve");
  assert.equal(await office.getByLabel("Name, spelled as on the passport").inputValue(), "BENSPECIMEN YACINE TESTI");
  await office.getByLabel("Place in the family").selectOption({ index: 1 });
  await say(office, "Approve and add this person").click();
  await office.waitForURL(url => !url.pathname.endsWith("/approve/"));

  const stored = hub.inHub(`
from field.models import AuditEntry, Document, Person
person, document = Person.objects.get(), Document.objects.get()
result = {"name": person.full_name, "dob": person.dob, "family": person.case and person.case.name,
          "document": [document.status, document.person_id == person.pk],
          "log": AuditEntry.first_broken()}`);
  assert.deepEqual(stored, { name: "BENSPECIMEN YACINE TESTI", dob: "1985-03-15", family: "Benspecimen",
    document: ["approved", true], log: null });
  assert.deepEqual([...phone.errors, ...office.errors], []);
});
