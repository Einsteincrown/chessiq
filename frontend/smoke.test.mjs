import assert from "node:assert/strict";
import {createServer} from "node:http";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {fileURLToPath} from "node:url";

const id = "11111111-1111-1111-1111-111111111111";
const received = [];
const mock = createServer(async (req,res)=>{
  let body="";
  for await (const chunk of req) body+=chunk;
  received.push({url:req.url,method:req.method,token:req.headers.authorization,body});
  const ready=req.url==="/ready";
  const events=req.url.endsWith("/events");
  res.writeHead(ready?503:req.method==="POST"?201:200,{"Content-Type":"application/json"});
  res.end(JSON.stringify(ready ? {checks:{database:true,redis:false}} :
    events ? [{event_type:"research_started",created_at:"2026-12-01",metadata:{internal_fixture:true}}] :
    {competition_id:id}));
});
mock.listen(0,"127.0.0.1");
await once(mock,"listening");
const reservation=createServer().listen(0,"127.0.0.1");
await once(reservation,"listening");
const port=reservation.address().port;
await new Promise(resolve=>reservation.close(resolve));
const origin="http://127.0.0.1:"+port;
const processEnv={...process.env,CHESSIQ_UI_PORT:String(port),
  CHESSIQ_API_ORIGIN:"http://127.0.0.1:"+mock.address().port,AGENT_EXECUTE_TOKEN:"fixture-only"};
const proxy=spawn(process.execPath,[fileURLToPath(new URL("./server.mjs",import.meta.url))],{env:processEnv});
try {
  await Promise.race([once(proxy.stdout,"data"),once(proxy,"exit").then(()=>{throw Error("Proxy stopped");})]);
  for (const route of ["/","/arena","/dashboard","/challenges","/agents","/evidence","/history","/rankings","/status","/workspace.js","/reference.css"]) {
    const response=await fetch(origin+route);
    assert.equal(response.status,200,route);
    assert.ok((await response.text()).length>0,route);
  }
  async function post(route,headers={},body) {
    return fetch(origin+"/api"+route,{method:"POST",headers,body});
  }
  assert.equal((await post("/evidence/snapshots",{Origin:"https://other.invalid"})).status,403);
  const headers={Origin:origin,"Content-Type":"application/json"};
  const snapshot=JSON.stringify({coin_id:"solana"});
  assert.equal((await post("/evidence/snapshots",headers,snapshot)).status,201);
  assert.deepEqual(received.at(-1),{url:"/api/v1/evidence/snapshots",method:"POST",token:"Bearer fixture-only",body:snapshot});
  for (const route of ["/competitions/from-snapshot",...["start","evaluate","attestation"].map(action=>"/competitions/"+id+"/"+action)]) {
    assert.equal((await post(route,headers,route.endsWith("from-snapshot")?"{}":undefined)).status,201);
  }
  assert.equal((await post("/agents/knight/execute",headers)).status,404);
  const activity=await fetch(origin+"/api/agent-runs/"+id+"/events");
  assert.deepEqual(await activity.json(),[{event_type:"research_started",created_at:"2026-12-01"}]);
  const ready=await fetch(origin+"/api/ready");
  assert.equal(ready.status,503);
  assert.deepEqual((await ready.json()).checks,{database:true,redis:false});
  console.log("Workspace routes, write allowlist, evidence body forwarding, sanitized activity, and readiness checks passed.");
} finally {
  proxy.kill();
  mock.close();
}
