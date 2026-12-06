import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtemp,readFile,mkdir,writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {once} from "node:events";
import {setTimeout as delay} from "node:timers/promises";

const chrome=process.env.CHESSIQ_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const base=process.env.CHESSIQ_TEST_ORIGIN || "http://127.0.0.1:4177";
const profile=await mkdtemp(join(tmpdir(),"chessiq-audit-"));
const browser=spawn(chrome,["--headless","--no-first-run","--disable-gpu","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],{stdio:"ignore",windowsHide:true});
const output=new URL("./screenshots/audit/",import.meta.url);
async function until(callback,description){
  for(let i=0;i<100;i++){
    try{const value=await callback();if(value)return value;}catch(error){if(i===99)throw error;}
    await delay(100);
  }
  throw Error("Timed out: "+description);
}
let ws;
try{
  const port=await until(async()=> (await readFile(join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0],"Chrome startup");
  const targets=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
  ws=new WebSocket(targets.find(target=>target.type==="page").webSocketDebuggerUrl);
  await once(ws,"open");
  let id=0;
  const pending=new Map();
  ws.addEventListener("message",({data})=>{
    const response=JSON.parse(data);
    const item=pending.get(response.id);
    if(!item)return;
    pending.delete(response.id);
    if(response.error)item.reject(Error(response.error.message));
    else item.resolve(response.result);
  });
  function send(method,params={}){
    return new Promise((resolve,reject)=>{
      pending.set(++id,{resolve,reject});
      ws.send(JSON.stringify({id,method,params}));
    });
  }
  async function evaluate(expression){
    const response=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if(response.exceptionDetails)throw Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
    return response.result.value;
  }
  async function navigate(path,marker){
    await send("Page.navigate",{url:base+path});
    await until(()=>evaluate(`location.pathname === ${JSON.stringify(path.split(/[?#]/)[0])} &&
      document.readyState !== "loading" && document.body.innerText.includes(${JSON.stringify(marker)})`),path+" content");
  }
  async function capture(name){
    const {data}=await send("Page.captureScreenshot",{format:"png"});
    await writeFile(new URL(name+".png",output),Buffer.from(data,"base64"));
  }
  await mkdir(output,{recursive:true});
  const routes=[
    ["/","Intelligence"],["/dashboard","Competition summary"],["/arena","LIVE BACKEND"],
    ["/challenges","Select evidence"],["/agents","Knight"],["/evidence","Load history"],
    ["/history","Open record"],["/rankings","Average score"],["/status","Integration configuration"]
  ];
  await send("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  for(const width of [1440,768,390]){
    await send("Emulation.setDeviceMetricsOverride",{width,height:width===390?844:1000,deviceScaleFactor:1,mobile:false});
    for(const [path,marker] of routes){
      await navigate(path,marker);
      await until(()=>evaluate('!document.querySelector("#workspace-notice")?.textContent.includes("Loading")'),"workspace loaded");
      const size=await evaluate(`({actual:document.documentElement.scrollWidth,viewport:innerWidth,
        overflow:[...document.querySelectorAll("main *")].filter(node=>
          node.getBoundingClientRect().right > innerWidth+1 && !node.closest(".table-wrap,.kinetic-band,.hero,.box pre")
        ).slice(0,8).map(node=>node.id || node.className || node.tagName)})`);
      assert.ok(size.actual<=size.viewport+1,JSON.stringify({path,width,...size}));
      if(width===1440 || ["/","/arena","/evidence"].includes(path)) await capture((path.slice(1)||"landing")+"-"+width);
    }
  }
  await navigate("/arena","LIVE BACKEND");
  await evaluate('document.querySelector("#mode").value="fixture";document.querySelector("#mode").dispatchEvent(new Event("change"));');
  assert.ok(await evaluate('document.body.innerText.includes("OFFLINE FIXTURE")'));
  assert.ok(await evaluate('document.querySelector("#operator").hidden'));
  await evaluate('document.querySelector("#mode").value="live";document.querySelector("#mode").dispatchEvent(new Event("change"));');
  const evidenceLink = "document.querySelector('#evidence a[href^=\"/evidence?snapshot=\"]')";
  await until(()=>evaluate(evidenceLink+"?.href"),"live fixture evidence link");
  const evidencePath=await evaluate("new URL("+evidenceLink+".href).search");
  await navigate("/evidence"+evidencePath,"Verify evidence hash");
  await evaluate('[...document.querySelectorAll("button")].find(button=>button.textContent==="Verify evidence hash").click()');
  await until(()=>evaluate('document.querySelector("#workspace-notice").textContent==="Evidence hash verified."'),"evidence hash verification");
  assert.ok(await evaluate('document.querySelector(".history-chart polyline").getAttribute("points").length>0'));
  await capture("evidence-snapshot-390");
  const createPath=await evaluate('new URL([...document.querySelectorAll("a")].find(a=>a.textContent==="Create competition with this evidence").href).search');
  await navigate("/arena"+createPath,"LIVE BACKEND");
  await evaluate('document.querySelector("#create-competition").requestSubmit()');
  await until(()=>evaluate('document.querySelector("#competition-actions button")?.textContent==="Start research"'),"competition creation");
  await send("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"no-preference"}]});
  await navigate("/","Intelligence");
  await until(()=>evaluate('document.querySelector(".char-word i")'),"kinetic heading");
  await evaluate('window.scrollTo({top:document.querySelector(".kinetic-band").offsetTop,behavior:"instant"})');
  await until(()=>evaluate('Number(document.querySelector(".kinetic-band").style.getPropertyValue("--band-travel"))>0'),"scroll-responsive movement");
  console.log("Nine pages at 1440, 768 and 390 px; no horizontal overflow; fixture toggle, database-backed evidence/chart, competition creation and kinetic scroll passed.");
}finally{
  ws?.close();
  browser.kill();
}
