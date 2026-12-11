import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import puppeteer from "puppeteer";

const ext=resolve(process.argv[2]);
const family=JSON.parse(await readFile(resolve(ext,"family.json"),"utf8"));
const browser=await puppeteer.launch({pipe:true,headless:false,enableExtensions:true,args:["--enable-unsafe-extension-debugging","--no-sandbox","--disable-dev-shm-usage"]});
try {
  const session=await browser.target().createCDPSession();
  const {id}=await session.send("Extensions.loadUnpacked",{path:ext});
  const base="chrome-extension://"+id+"/";
  const tab=await (await browser.waitForTarget(t=>t.url()===base+"visa.html")).page();
  await tab.bringToFront();
  await tab.waitForSelector(".source");
  await tab.click(".source");
  await tab.waitForSelector("dialog[open] img");
  await tab.click("#close");
  for(const traveler of family.travelers){
    await tab.bringToFront();
    await tab.evaluate(async()=>{const w=await chrome.windows.getCurrent();await chrome.windows.update(w.id,{focused:true});window.scrollTo(0,0);});
    await tab.waitForFunction(()=>document.hasFocus());
    await tab.locator("#choose").click();
    console.log("Requested popup",traveler.document_number,await tab.evaluate(()=>document.querySelector("#status").textContent));
    const target=await browser.waitForTarget(t=>t.url()===base+"popup.html",{timeout:10000});
    const popup=await target.asPage();
    await popup.waitForSelector(".person");
    await popup.type("#search",traveler.document_number);
    await popup.waitForFunction(()=>document.querySelectorAll(".person").length===1);
    await popup.click(".person");
    await popup.click("#fill");
    await tab.waitForFunction(name=>document.querySelector("[name=given_names]").value===name,{},traveler.given_names);
    const fields=await tab.$$eval("form [name]",els=>Object.fromEntries(els.map(e=>[e.name,e.value])));
    assert.equal(Object.keys(fields).length,8);
    for(const [key,value] of Object.entries(fields)) assert.equal(value,traveler[key],key);
    await popup.evaluate(()=>setTimeout(()=>window.close(),0));
    await new Promise(resolve=>{if(!browser.targets().includes(target))resolve();else browser.on("targetdestroyed",t=>{if(t===target)resolve()})});
    await tab.click("[type=submit]");
    await tab.waitForFunction(()=>document.querySelector("#status").textContent.includes("validée"));
    console.log("PASS",traveler.document_number,"8 fields, local validation");
  }
  await tab.click("[type=reset]");
  await tab.waitForFunction(()=>document.querySelector("#count").textContent==="0 / 8");
  console.log("PASS reset",await browser.version());
} finally {await browser.close();}
