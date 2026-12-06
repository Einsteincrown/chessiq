const main = document.querySelector("#workspace-body");
const notice = document.querySelector("#workspace-notice");
const query = new URLSearchParams(location.search);
const pages = {
  "/dashboard": ["Overview","Follow competitions and start a new investigation."],
  "/challenges": ["Challenges","Choose a question to investigate using historical evidence."],
  "/agents": ["Agents","Research, analysis, and critical review."],
  "/evidence": ["Evidence explorer","Chart historical observations and save a snapshot for a competition."],
  "/history": ["Competition history","Open prior competitions, their timelines, and saved replays."],
  "/rankings": ["Rankings","Compare agents across evaluated competitions."],
  "/status": ["System status","Check service availability and integration configuration."]
};
const [title, summary] = pages[location.pathname];
document.title = title+" · Chessiq";
document.querySelector("#page-title").textContent = title;
document.querySelector("#page-summary").textContent = summary;
for (const link of document.querySelectorAll(".workspace-nav a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current","page");
}

function el(tag, value, parent, className) {
  const node = document.createElement(tag);
  if (value != null) node.textContent = value;
  if (className) node.className = className;
  parent.append(node);
  return node;
}
function link(parent,text,href) {
  const node=el("a",text,parent,"button outline");
  node.href=href;
  return node;
}
function box(parent,heading) {
  const node=el("section",null,parent,"box");
  el("h2",heading,node);
  return node;
}
function list(parent,names) {
  const grid=el("dl",null,parent,"metric-list");
  for (const [name,value] of names) {
    const row=el("div",null,grid);
    el("dt",name,row);
    el("dd",value,row);
  }
}
function label(value) {
  return String(value).replaceAll("_"," ").replaceAll("-"," ").toLowerCase();
}
async function api(path,options={}) {
  const response=await fetch("/api"+path,{...options,signal:AbortSignal.timeout(23000)});
  const data=await response.json();
  if (!response.ok && !(path === "/ready" && data.checks)) {
    if (response.status===502) throw Error("The configured backend or its upstream service is unavailable.");
    if ([401,403].includes(response.status)) throw Error("The backend rejected access. Check the operator configuration.");
    throw Error("The backend returned HTTP "+response.status+".");
  }
  return data;
}
function table(parent,headers,records) {
  const wrap=el("div",null,parent,"table-wrap");
  wrap.tabIndex=0;
  wrap.setAttribute("role","region");
  wrap.setAttribute("aria-label",headers.join(", "));
  const table=el("table",null,wrap);
  const head=el("tr",null,el("thead",null,table));
  for (const title of headers) el("th",title,head).scope="col";
  const body=el("tbody",null,table);
  for (const values of records) {
    const row=el("tr",null,body);
    for (const value of values) {
      const cell=el("td",typeof value === "object" ? null : value,row);
      if (typeof value === "object") link(cell,value.text,value.href);
    }
  }
}
const arena = (id, hash="") => "/arena?competition="+encodeURIComponent(id)+hash;
async function history(parent, paginate=false) {
  const output=el("div",null,parent);
  let offset=0;
  async function render() {
    output.replaceChildren();
    el("p","Loading competitions…",output);
    try {
      const rows=await api("/competitions?limit=20&offset="+offset);
      output.replaceChildren();
      if (!rows.length) el("p","No competitions on this page.",output);
      else table(output,["Competition","Status","Created","Open"],rows.map(row=>[
        row.competition_id,label(row.status),new Date(row.created_at).toLocaleDateString(),
        {text:"Open record",href:arena(row.competition_id,"#timeline")}
      ]));
      if (paginate) {
        const controls=el("div",null,output,"action-row");
        const previous=el("button","Previous",controls,"button outline");
        previous.disabled=offset===0;
        previous.onclick=()=>{offset-=20;render();};
        const next=el("button","Next",controls,"button outline");
        next.disabled=rows.length<20;
        next.onclick=()=>{offset+=20;render();};
      }
    } catch(error) { output.replaceChildren();el("p",error.message,output); }
  }
  await render();
}
async function dashboard() {
  const overview=box(main,"Competition summary");
  const actions=el("div",null,overview,"action-row");
  link(actions,"Choose a challenge","/challenges");
  link(actions,"Explore evidence","/evidence");
  const recent=box(main,"Recent competitions");
  await Promise.all([history(recent),api("/dashboard").then(data=>list(overview,[
      ["Total",data.competition_count],...Object.entries(data.competitions_by_status).map(([key,value])=>[label(key),value])
    ])).catch(error=>el("p",error.message,overview))]);
}
async function challenges() {
  const templates=await api("/challenges/templates");
  if (!templates.length) return el("p","No challenge templates are available.",main);
  const grid=el("div",null,main,"workspace-grid");
  for (const template of templates) {
    const panel=box(grid,template.template_id.replace(/-v\d+$/,"").replaceAll("-"," "));
    el("p",template.description_template.replaceAll("{asset}","your selected asset"),panel);
    list(panel,[["Difficulty",template.difficulty],["Category",label(template.category)]]);
    link(panel,"Select evidence","/evidence?template="+encodeURIComponent(template.template_id));
  }
}
async function agents() {
  const profiles=await api("/agents");
  if (!profiles.length) return el("p","No profiles are available.",main);
  const grid=el("div",null,main,"workspace-grid");
  for (const agent of profiles) {
    const panel=box(grid,agent.name);
    if (["knight","bishop","rook"].includes(agent.agent_id)) {
      const art=el("img",null,panel,"agent-art");
      art.src="/assets/"+agent.agent_id+".svg";
      art.alt="";
    }
    el("small",agent.role,panel);
    el("p",agent.strategy,panel);
  }
}
function field(form,labelText,name,type,value) {
  const wrapper=el("label",labelText,form);
  const input=el("input",null,wrapper);
  input.name=name;
  input.type=type;
  input.value=value;
  input.required=true;
  return input;
}
function utcDay(value){return new Date(value+"T00:00:00Z").toISOString();}
function dateOffset(days) {return new Date(Date.now()-days*86400000).toISOString().slice(0,10);}
function chart(parent,dataset) {
  const controls=el("label","Metric ",parent);
  const select=el("select",null,controls);
  for (const [key,name] of [["prices","Price"],["market_caps","Market cap"],["total_volumes","Volume"]]) select.add(new Option(name,key));
  const plot=el("div",null,parent);
  function render() {
    plot.replaceChildren();
    const points=(dataset[select.value] || []).filter(point=>Number.isFinite(point.value)).sort(
      (a,b)=>Date.parse(a.timestamp)-Date.parse(b.timestamp));
    if (!points.length) return el("p","No observations for this metric.",plot);
    const times=points.map(point=>Date.parse(point.timestamp));
    const values=points.map(point=>point.value);
    const min=values.reduce((a,b)=>Math.min(a,b),Infinity);
    const max=values.reduce((a,b)=>Math.max(a,b),-Infinity);
    const ns="http://www.w3.org/2000/svg";
    const svg=document.createElementNS(ns,"svg");
    svg.setAttribute("viewBox","0 0 640 220");
    svg.setAttribute("role","img");
    svg.setAttribute("aria-label",select.options[select.selectedIndex].text+" over time");
    svg.classList.add("history-chart");
    const line=document.createElementNS(ns,"polyline");
    line.setAttribute("points",points.map((point,i)=>{
      const x=16+(times.length===1 ? .5 : (times[i]-times[0])/Math.max(1,times.at(-1)-times[0]))*608;
      const y=16+(max===min ? .5 : (max-point.value)/(max-min))*188;
      return x+","+y;
    }).join(" "));
    svg.append(line);
    plot.append(svg);
    list(plot,[["Observations",points.length],["First",points[0].value],["Last",points.at(-1).value],
      ["Range",points[0].timestamp.slice(0,10)+" to "+points.at(-1).timestamp.slice(0,10)]]);
  }
  select.addEventListener("change",render);
  render();
}
function evidence() {
  const search=box(main,"Historical market data");
  const form=el("form",null,search,"workspace-form");
  const coin=field(form,"CoinGecko asset ID","coin","text","solana");
  coin.pattern="[A-Za-z0-9\\-]{1,100}";
  const start=field(form,"From date (UTC)","start","date",dateOffset(9));
  const end=field(form,"To date (UTC)","end","date",dateOffset(2));
  end.max=dateOffset(0);
  const preview=el("button","Load history",form,"button solid");
  preview.type="submit";
  const save=el("button","Save evidence snapshot",form,"button outline");
  save.type="submit";
  const result=box(main,"Observations");
  const output=el("div",null,result);
  el("p","Choose a date range to see observations.",output);
  const lookup=box(main,"Open a saved snapshot");
  const lookupForm=el("form",null,lookup,"workspace-form");
  const id=field(lookupForm,"Snapshot ID","id","text",query.get("snapshot") || "");
  id.pattern="[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}";
  el("button","Inspect snapshot",lookupForm,"button outline").type="submit";
  let busy=false;
  async function run(operation) {
    if (busy) return;
    busy=true;
    notice.textContent="Loading evidence…";
    output.replaceChildren();
    try {await operation();notice.textContent="Evidence loaded.";}
    catch(error){notice.textContent=error.message;el("p","No observations to display.",output);}
    finally {busy=false;}
  }
  function snapshot(data) {
    id.value=data.id;
    list(output,[["Snapshot ID",data.id],["Source",data.provider],["SHA-256",data.sha256]]);
    const actions=el("div",null,output,"action-row");
    const verify=el("button","Verify evidence hash",actions,"button outline");
    verify.onclick=async()=>{
      verify.disabled=true;
      notice.textContent="Checking the evidence hash…";
      try{
        const check=await api("/evidence/snapshots/"+encodeURIComponent(data.id)+"/verify");
        notice.textContent=check.valid ? "Evidence hash verified." : "Evidence hash does not match.";
      }catch(error){notice.textContent=error.message;}
      finally{verify.disabled=false;}
    };
    const params=new URLSearchParams({snapshot:data.id});
    if(query.has("template")) params.set("template",query.get("template"));
    link(actions,"Create competition with this evidence","/arena?"+params+"#operator");
    chart(output,data.normalized_dataset);
  }
  form.onsubmit=event=>{
    event.preventDefault();
    if (start.value>=end.value){notice.textContent="The end date must follow the start date.";return;}
    const range={from_date:utcDay(start.value),to_date:utcDay(end.value),vs_currency:"usd"};
    run(async()=>{
      if(event.submitter===save) {
        snapshot(await api("/evidence/snapshots",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({coin_id:coin.value,...range})}));
      } else {
        const data=await api("/market/coins/"+encodeURIComponent(coin.value)+"/history?"+new URLSearchParams(range));
        chart(output,data);
      }
    });
  };
  lookupForm.onsubmit=event=>{
    event.preventDefault();
    run(async()=>snapshot(await api("/evidence/snapshots/"+encodeURIComponent(id.value))));
  };
  if(id.value && id.checkValidity()) lookupForm.requestSubmit();
}
async function rankings() {
  const rows=await api("/leaderboard");
  if (!rows.length) return el("p","Rankings appear after competitions are evaluated.",main);
  table(main,["Rank","Agent","Average score","Competitions","Wins including ties"],
    rows.map(row=>[row.rank,row.agent_id,row.average_score,row.competitions,row.wins_including_ties]));
}
async function status() {
  const services=box(main,"Service checks");
  const config=box(main,"Integration configuration");
  const [health,ready,integrations]=await Promise.allSettled(["/health","/ready","/integrations"].map(path=>api(path)));
  const checks=ready.value?.checks;
  list(services,[["FastAPI",health.status==="fulfilled" ? "Reachable" : "Unavailable"],
    ["PostgreSQL",checks ? (checks.database ? "Reachable" : "Unavailable") : "Unknown"],
    ["Redis",checks ? (checks.redis ? "Reachable" : "Unavailable") : "Unknown"]]);
  list(config,["openai","coingecko","devnet_signer"].map(key=>[label(key),
    integrations.value ? (integrations.value.configured[key] ? "Configured" : "Missing") : "Unknown"]));
  el("p","Configuration does not verify provider connectivity or a devnet transaction.",config);
  const refresh=el("button","Check again",main,"button outline");
  refresh.onclick=()=>location.reload();
}
const render={"/dashboard":dashboard,"/challenges":challenges,"/agents":agents,"/evidence":evidence,
  "/history":()=>history(box(main,"Saved records"),true),"/rankings":rankings,"/status":status};
if(location.pathname !== "/evidence") notice.textContent="Loading workspace…";
try {await render[location.pathname]();if(location.pathname!=="/evidence") notice.textContent="";}
catch(error){notice.textContent=error.message;const button=el("button","Retry",main,"button outline");button.onclick=()=>location.reload();}
