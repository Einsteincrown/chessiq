const byId = id => document.getElementById(id);
const mode = byId("mode");
const select = byId("competition");
const operator = byId("operator");
const createForm = byId("create-competition");
const competitionActions = byId("competition-actions");
const initial = new URLSearchParams(location.search);
createForm.elements.snapshot.value = initial.get("snapshot") || "";
if (initial.has("snapshot")) createForm.closest("details").open = true;
let pendingWrite = false;
let createRequest;
const panels = ["challenge","submissions","scores","timeline","evidence","leaderboard"];
const profiles = ["knight","bishop","rook"];
let generation = 0;
let loading = false;
let cursor = 0;
let lastStatus = "";
const fixtureRounds = ["Independent research","Cross-examination","Defense and rebuttal","Correction","Final submission"];
const stageStates = ["RESEARCH","CROSS_EXAMINATION","DEFENSE","CORRECTION","FINAL_SUBMISSION"];
function stages(status, rounds = []) {
  const parent = byId("stages");
  const next = JSON.stringify([status, rounds.map(round => [round.round_number, round.status])]);
  if (parent.dataset.state === next) return;
  parent.dataset.state = next;
  parent.replaceChildren();
  fixtureRounds.forEach((label, index) => {
    const item = node("li", label, parent);
    if (rounds.some(round => round.round_number === index + 1 && round.status === "completed")) {
      item.dataset.stage = "complete";
      node("span", " ✓", item);
    } else if (stageStates[index] === status) {
      item.setAttribute("aria-current", "step");
    }
  });
}
function node(tag, text, parent) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  parent?.append(element);
  return element;
}
function put(id, text) {
  byId(id).replaceChildren();
  node("p",text,byId(id));
}
function details(parent, title, payload) {
  const item = node("details",undefined,parent);
  node("summary",title,item);
  node("pre",JSON.stringify(payload,null,2),item);
}
function submissionDetails(parent, submission) {
  const item = node("details",undefined,parent);
  node("summary",submission.agent_id+" · "+submission.submission_type, item);
  const payload = submission.payload || {};
  if (typeof payload.summary === "string") node("p",payload.summary,item);
  const entries = [["Claims",payload.claims || payload.factual_claims],["Objections",payload.objections],
    ["Rebuttals",payload.responses],["Revised claims",payload.revised_claims],["Withdrawn claims",payload.withdrawn_claims]];
  for (const [label, values] of entries) {
    if (!Array.isArray(values) || !values.length) continue;
    node("h3",label,item);
    const list = node("ul",undefined,item);
    for (const value of values) {
      if (!value || typeof value !== "object") {
        node("li",String(value),list);
        continue;
      }
      const text = [value.action, value.statement || value.explanation || value.claim_id].filter(Boolean).join(" · ");
      node("li",text || "Open the structured record below for details.",list);
    }
  }
  if (payload.final_answer && typeof payload.final_answer === "object") details(item,"Final answer",payload.final_answer);
  details(item,"Structured record",payload);
}
async function api(path, options = {}) {
  const response = await fetch("/api"+path,{signal:AbortSignal.timeout(options.method ? 23000 : 8500),...options});
  if (!response.ok) throw Error("HTTP "+response.status);
  return response.json();
}
async function writeCompetition(path, body) {
  if (pendingWrite || mode.value !== "live") return;
  pendingWrite = true;
  const controls = [...operator.querySelectorAll("button")];
  controls.forEach(button => button.disabled = true);
  const version = generation;
  notice("LIVE · Sending competition request…");
  try {
    const result = await api(path,{method:"POST",...(body ? {headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {})});
    if (version === generation) {
      if (body) createRequest = undefined;
      await connect(result.competition_id || select.value);
    }
  } catch (error) {
    if (version === generation) notice("LIVE · Request could not be confirmed ("+error.message+"). Refresh to check the saved state.");
  } finally {
    pendingWrite = false;
    operator.querySelectorAll("button").forEach(button => button.disabled = false);
  }
}
createForm.addEventListener("submit", event => {
  event.preventDefault();
  const snapshot = createForm.elements.snapshot.value.trim();
  const template = createForm.elements.template.value;
  if (!template || !snapshot) return;
  if (createRequest?.snapshot_id !== snapshot || createRequest?.template_id !== template) {
    createRequest = {snapshot_id:snapshot,template_id:template,idempotency_key:"arena-"+crypto.randomUUID()};
  }
  writeCompetition("/competitions/from-snapshot",createRequest);
});
function renderActions(record) {
  competitionActions.replaceChildren();
  const operation = {CREATED:["Start research","start"],AWAITING_EVALUATION:["Evaluate competition","evaluate"]}[record.status];
  if (!operation) return;
  const button = node("button",operation[0],competitionActions);
  button.className = "button solid";
  button.disabled = pendingWrite;
  button.addEventListener("click",()=>writeCompetition("/competitions/"+record.competition_id+"/"+operation[1]));
}
function notice(text) { byId("notice").textContent = text; }
function agentPanels(participants=[]) {
  const parent = byId("agents");
  parent.replaceChildren();
  for (const agent of profiles) {
    const box = node("div",undefined,parent);
    const image = node("img",undefined,box);
    image.src = "/assets/"+agent+".svg";
    image.alt = "";
    node("strong",agent,box);
    const participant = participants.find(item => item.agent_id === agent);
    node("p",participant?.status?.replaceAll("_"," ") || "—",box);
    if (participant?.research_run_id) {
      const id=encodeURIComponent(participant.research_run_id);
      action(box,"Research activity","/agent-runs/"+id+"/events","Saved research events",generation,events=>
        events.map(event=>({event:event.event_type,at:event.created_at})));
    }
  }
}
function fixture() {
  select.replaceChildren(new Option("Protocol walkthrough","fixture"));
  notice("OFFLINE FIXTURE · Synthetic walkthrough. No live agent activity.");
  agentPanels();
  stages("fixture");
  put("challenge","How much did a sample asset’s price change between observations of 100 and 120? These values are synthetic.");
  put("submissions","The fixture illustrates the five competition rounds.");
  fixtureRounds.forEach((round,index)=>details(byId("submissions"),round,{round:index+1,source:"Offline fixture"}));
  byId("timeline").replaceChildren();
  fixtureRounds.forEach(round=>node("li",round,byId("timeline")));
  put("scores","Sample calculation: (120 − 100) ÷ 100 = 20%. Switch to Live backend to view saved rankings.");
  put("evidence","The sample observations have no stored evidence snapshot or blockchain receipt.");
  put("leaderboard","Live evaluations populate the leaderboard.");
}
function successful(result) { return result.status === "fulfilled" ? result.value : null; }
function scores(parent, list) {
  for(const entry of list) {
    const label = "#"+entry.rank+" "+entry.agent_id+" · "+(entry.score ?? entry.average_score);
    if (entry.components) details(parent,label,{components:entry.components,verification:entry.verification});
    else node("p",label,parent);
  }
}
function action(parent, label, path, title, version, transform = value => value) {
  const button = node("button",label,parent);
  button.className = "button outline";
  button.type = "button";
  button.addEventListener("click",async()=>{
    button.disabled = true;
    try {
      const result = await api(path);
      if (version === generation) {
        const item = node("details",undefined,parent);
        item.open = true;
        node("summary",title,item);
        node("pre",JSON.stringify(transform(result),null,2),item);
        button.remove();
      }
    } catch {
      if (version === generation) {
        notice(title+" unavailable. Try again when the backend is ready.");
        button.disabled = false;
      }
    }
  });
}
async function competition(version, refresh=false) {
  const id = select.value;
  if (!id || version !== generation) return;
  const base = "/competitions/"+encodeURIComponent(id);
  const routes = ["","/challenge","/participants","/rounds","/submissions","/evaluation","/attestation","/events?after="+cursor];
  const results = await Promise.allSettled(routes.map(path=>api(base+path)));
  if (version !== generation || id !== select.value) return;
  const [record, challenge, participants, rounds, submissions, report, attestation, events] = results.map(successful);
  if (!record) {
    notice("LIVE · Competition unavailable. The connection will retry.");
    return;
  }
  notice("LIVE BACKEND · "+record.status.replaceAll("_"," ")+(events === null ? " · Event connection interrupted" : ""));
  for (const event of events || []) {
    if (event.sequence_number <= cursor) continue;
    cursor = event.sequence_number;
    const entry = node("li",undefined,byId("timeline"));
    details(entry,"#"+cursor+" "+event.event_type.replaceAll("_"," "),event.payload);
    if (byId("timeline").children.length > 300) byId("timeline").firstElementChild.remove();
  }
  if (refresh && record.status === lastStatus && !events?.length && challenge && rounds && submissions) return;
  lastStatus = record.status;
  renderActions(record);
  agentPanels(participants || []);
  stages(record.status, rounds || []);
  put("challenge",challenge?.research_question || "Challenge details unavailable.");
  if (challenge) details(byId("challenge"),challenge.title,{category:challenge.category,difficulty:challenge.difficulty,start:challenge.historical_start,end:challenge.historical_end});
  put("submissions",rounds?.length ? "Saved rounds and locked submissions" : "No completed rounds available.");
  for (const round of rounds || []) details(byId("submissions"),round.round_number+" · "+round.round_type.replaceAll("_"," ")+" · "+round.status,round.payload);
  for (const submission of submissions || []) submissionDetails(byId("submissions"),submission);
  action(byId("submissions"),"Load replay",base+"/replay","Competition replay",version);
  put("scores",report ? "Result commitment "+report.result_sha256 : "Evaluation report unavailable.");
  if (report) scores(byId("scores"),report.report.rankings);
  put("evidence",attestation ? "Saved devnet attestation · "+attestation.status : "No saved attestation available.");
  if (attestation) {
    details(byId("evidence"),"Saved commitment",attestation);
    action(byId("evidence"),"Check devnet finality",base+"/attestation/verify","Live verification",version);
  }
  if (report) {
    action(byId("evidence"),"View commitment payload",base+"/attestation-payload","Result commitment",version);
    if (!attestation || attestation.status !== "finalized") {
      const anchor=node("button",attestation ? "Resume devnet submission" : "Submit to Solana devnet",byId("evidence"));
      anchor.className="button outline";
      anchor.addEventListener("click",()=>{
        if (window.confirm("Submit the saved competition commitment to Solana devnet?")) {
          writeCompetition(base+"/attestation");
        }
      });
    }
  }
  for (const item of challenge?.evidence || []) {
    details(byId("evidence"),"Snapshot "+item.snapshot_id,item);
    const explorer=node("a","Open in Evidence Explorer",byId("evidence"));
    explorer.className="button outline";
    explorer.href="/evidence?snapshot="+encodeURIComponent(item.snapshot_id);
    const path = "/evidence/snapshots/"+encodeURIComponent(item.snapshot_id);
    action(byId("evidence"),"Inspect snapshot",path,"Evidence snapshot",version);
    action(byId("evidence"),"Verify snapshot",path+"/verify","Evidence verification",version);
  }
}
async function connect(preferred = select.value || initial.get("competition")) {
  const version = ++generation;
  cursor = 0;
  lastStatus = "";
  operator.hidden = true;
  competitionActions.replaceChildren();
  if (mode.value === "fixture") { fixture(); return; }
  select.replaceChildren();
  for (const id of panels) byId(id).replaceChildren();
  agentPanels();
  stages("loading");
  notice("LIVE · Connecting to the backend…");
  try {
    const [records, board, dashboard, templates] = await Promise.allSettled([api("/competitions?limit=50"),api("/leaderboard"),api("/dashboard"),api("/challenges/templates")]);
    if (version !== generation) return;
    const entries = successful(records);
    if (!entries) throw Error("List unavailable");
    operator.hidden = false;
    createForm.elements.template.replaceChildren(...(successful(templates) || []).map(
      template => new Option(template.template_id.replace(/-v\d+$/,"").replaceAll("-"," "),template.template_id)));
    if (initial.has("template") && Array.from(createForm.elements.template.options).some(option=>option.value===initial.get("template"))) {
      createForm.elements.template.value=initial.get("template");
    }
    put("leaderboard",successful(board)?.length ? "Ranked agents" : "No leaderboard entries available.");
    scores(byId("leaderboard"),successful(board) || []);
    for (const item of entries) select.add(new Option(item.competition_id+" · "+item.status,item.competition_id));
    if (entries.some(item => item.competition_id === preferred)) select.value = preferred;
    else if (preferred && /^[a-f0-9-]{36}$/i.test(preferred)) {
      try {
        const record=await api("/competitions/"+preferred);
        if (version !== generation) return;
        select.add(new Option(record.competition_id+" · "+record.status,record.competition_id,true,true));
      } catch {
        if (version !== generation) return;
        notice("LIVE · Requested competition is unavailable. Select another saved record.");
        return;
      }
    }
    if (!select.options.length) {
      notice("LIVE · No competitions available.");
      put("challenge","Competition count: "+(successful(dashboard)?.competition_count ?? "Unavailable"));
      return;
    }
    await competition(version);
  } catch {
    if (version !== generation) return;
    notice("LIVE · Backend unavailable or unauthorized. Use Refresh to retry.");
    put("challenge","No live records loaded.");
  }
}
mode.addEventListener("change",()=>connect());
byId("refresh").addEventListener("click",()=>connect());
select.addEventListener("change",()=>{
  cursor = 0;
  lastStatus = "";
  ++generation;
  byId("timeline").replaceChildren();
  competition(generation);
});
setInterval(async()=>{
  if (mode.value !== "live" || !select.value || loading || pendingWrite || document.hidden) return;
  loading = true;
  try { await competition(generation,true); }
  finally { loading = false; }
},5000);
connect();
