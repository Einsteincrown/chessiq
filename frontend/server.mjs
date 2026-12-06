import {createServer} from "node:http";
import {readFile} from "node:fs/promises";
const upstream = process.env.CHESSIQ_API_ORIGIN || "http://127.0.0.1:8000";
const port = Number(process.env.CHESSIQ_UI_PORT || 4173);
const origin = new URL(upstream);
if (!["http:", "https:"].includes(origin.protocol) || origin.username || origin.password) throw Error("Invalid API origin");
const assetPattern = /^\/assets\/(?:knight|bishop|rook|emblem)\.svg$/;
const apiPattern = /^\/(?:dashboard|agents|leaderboard|challenges\/templates|competitions(?:\/[a-f0-9-]{36}(?:\/(?:challenge|events|participants|rounds|submissions|replay|evaluation|attestation(?:\/verify)?))?)?|evidence\/snapshots\/[a-f0-9-]{36}(?:\/verify)?)$/i;
const workspacePages = ["/dashboard","/challenges","/agents","/evidence","/history","/rankings","/status"];
const staticFiles = new Map([["/","index.html"],["/arena","arena.html"],["/style.css","style.css"],["/reference.css","reference.css"],["/app.js","app.js"],["/arena.js","arena.js"],["/workspace.js","workspace.js"], ...workspacePages.map(path=>[path,"workspace.html"])]);
const workspaceApi = /^\/(?:health|ready|integrations|market\/coins\/[a-z0-9-]+\/history|agent-runs\/[a-f0-9-]{36}(?:\/events)?|competitions\/[a-f0-9-]{36}\/attestation-payload)$/i;
const mime = {html:"text/html; charset=utf-8",js:"text/javascript; charset=utf-8",css:"text/css; charset=utf-8",svg:"image/svg+xml"};
function json(response, status, value) {
  response.writeHead(status, {"Content-Type":"application/json","Cache-Control":"no-store"});
  response.end(JSON.stringify(value));
}
createServer(async (request, response) => {
  response.setHeader("X-Content-Type-Options","nosniff");
  response.setHeader("Referrer-Policy","no-referrer");
  if (request.headers.host !== "localhost:"+port && request.headers.host !== "127.0.0.1:"+port) return json(response,403,{detail:"Invalid host"});
  const url = new URL(request.url,"http://localhost");
  const path = url.pathname;
  if (path.startsWith("/api/")) {
    const route = path.slice(4);
    const write = request.method === "POST";
    const allowedWrite = /^\/(?:evidence\/snapshots|competitions\/(?:from-snapshot|[a-f0-9-]{36}\/(?:start|evaluate|attestation)))$/i;
    if (request.method !== "GET" && !write) return json(response,405,{detail:"Unsupported method"});
    if (!(write ? allowedWrite.test(route) : apiPattern.test(route) || workspaceApi.test(route))) return json(response,404,{detail:"Unknown API route"});
    if (write && request.headers.origin !== "http://"+request.headers.host) {
      return json(response,403,{detail:"Arena controls require a same-origin request"});
    }
    try {
      const token = process.env.AGENT_EXECUTE_TOKEN;
      let body;
      if (write && (route.endsWith("/from-snapshot") || route === "/evidence/snapshots")) {
        let size = 0;
        const chunks = [];
        for await (const chunk of request) {
          size += chunk.length;
          if (size > 4096) return json(response,413,{detail:"Competition request is too large"});
          chunks.push(chunk);
        }
        body = Buffer.concat(chunks);
      }
      const operational = route === "/health" || route === "/ready";
      const result = await fetch(new URL((operational ? "" : "/api/v1")+route+url.search,origin), {
        method:request.method, body,
        headers:{...(token ? {Authorization:"Bearer "+token} : {}), ...(body ? {"Content-Type":"application/json"} : {})},
        redirect:"error", signal:AbortSignal.timeout(write ? 20000 : 6500)
      });
      if (!result.ok && !(route === "/ready" && result.status === 503)) return json(response,result.status,{detail:"Backend returned HTTP "+result.status});
      const data = await result.json();
      // Workspace activity needs timestamps and event types. Keep research metadata in the operator API.
      const publicData = /^\/agent-runs\/[a-f0-9-]{36}\/events$/i.test(route)
        ? data.map(({event_type,created_at})=>({event_type,created_at}))
        : data;
      return json(response,result.status,publicData);
    } catch { return json(response,502,{detail:"Could not reach the Chessiq backend"}); }
  }
  if (request.method !== "GET") return json(response,405,{detail:"Unsupported method"});
  const file = staticFiles.get(path) || (assetPattern.test(path) ? path.slice(1) : null);
  if (!file) return json(response,404,{detail:"Page not found"});
  try {
    const body = await readFile(new URL(file,import.meta.url));
    response.writeHead(200,{"Content-Type":mime[file.split(".").at(-1)]});
    response.end(body);
  } catch { json(response,404,{detail:"File unavailable"}); }
}).listen(port,"127.0.0.1",()=>console.log("Chessiq preview on http://127.0.0.1:"+port));
