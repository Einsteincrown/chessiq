const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const tabs = [...document.querySelectorAll(".lab-tabs button")];
const lab = document.querySelector("#lab-view");
const examples = [
  ["Observations", "100 → 120", "Two illustrative price observations."],
  ["Calculation", "(120 − 100) / 100", "Subtract the initial value and divide by it to calculate relative change."],
  ["Structured claim", "+20%", "The stated percentage can be recomputed from the cited observations."]
];
function selectExample(index, focus = false) {
  tabs.forEach((tab, i) => {
    tab.setAttribute("aria-selected", String(i === index));
    tab.tabIndex = i === index ? 0 : -1;
  });
  lab.setAttribute("aria-labelledby", tabs[index].id);
  lab.querySelectorAll("small,strong,p").forEach((element, i) => {
    element.textContent = examples[index][i];
  });
  if (focus) tabs[index].focus();
  if (!reduced.matches) lab.animate([
    {transform:"translateY(8px)",opacity:.6},
    {transform:"translateY(0)",opacity:1}
  ], {duration:300,easing:"cubic-bezier(.2,.8,.2,1)"});
}
tabs.forEach((tab,index) => {
  tab.addEventListener("click", () => selectExample(index));
  tab.addEventListener("keydown", event => {
    const keys = {ArrowRight:(index+1)%tabs.length,ArrowLeft:(index+tabs.length-1)%tabs.length,Home:0,End:tabs.length-1};
    if (!Object.hasOwn(keys,event.key)) return;
    event.preventDefault();
    selectExample(keys[event.key],true);
  });
});

if (!reduced.matches && "IntersectionObserver" in window) {
  document.documentElement.classList.add("motion");
  const headlines = [...document.querySelectorAll("[data-words], .story h2")];
  const heroHeadline = document.querySelector(".hero h1");
  heroHeadline.setAttribute("aria-label", [...heroHeadline.querySelectorAll("b")]
    .map(line => line.textContent.trim()).join(" "));
  const characters = document.querySelectorAll(".hero h1 b, .cards h3");
  for (const heading of characters) {
    const target = heading.querySelector("em") || heading;
    const label = target.textContent;
    if (heading.matches(".cards h3")) heading.setAttribute("aria-label",label);
    target.replaceChildren(...label.split(/(\s+)/).map(token => {
      if (!token.trim()) return document.createTextNode(token);
      const group = document.createElement("span");
      group.className = "char-word";
      group.setAttribute("aria-hidden","true");
      for (const [index,letter] of Array.from(token).entries()) {
        const character = document.createElement("i");
        character.textContent = letter;
        character.style.setProperty("--char-index",index);
        group.append(character);
      }
      return group;
    }));
  }
  for (const heading of headlines) {
    let index = 0;
    for (const part of [...heading.childNodes]) {
      if (part.nodeType !== Node.TEXT_NODE) continue;
      const fragment = document.createDocumentFragment();
      for (const token of part.textContent.split(/(\s+)/)) {
        if (!token.trim()) { fragment.append(token); continue; }
        const clip = document.createElement("span");
        const word = document.createElement("span");
        clip.className = "word-clip";
        word.className = "word";
        word.style.setProperty("--word-index",index++);
        word.textContent = token;
        clip.append(word);
        fragment.append(clip);
      }
      part.replaceWith(fragment);
    }
  }
  const counters = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      counters.unobserve(entry.target);
      const target = Number(entry.target.dataset.count);
      const start = performance.now();
      function count(now) {
        const progress = reduced.matches ? 1 : Math.min(1,(now-start)/520);
        entry.target.textContent = Math.round(target * progress);
        if (progress < 1) requestAnimationFrame(count);
      }
      requestAnimationFrame(count);
    }
  });
  document.querySelectorAll("[data-count]").forEach(item => counters.observe(item));
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) if (entry.isIntersecting) {
      entry.target.classList.add("visible");
      observer.unobserve(entry.target);
    }
  }, {threshold: .12});
  document.querySelectorAll(".flow").forEach(flow => {
    flow.insertAdjacentHTML("beforeend", '<svg aria-hidden="true" viewBox="0 0 100 2" preserveAspectRatio="none"><path pathLength="1" d="M0 1H100"/></svg>');
  });
  document.querySelectorAll(".rubric div").forEach((row, index) => {
    row.style.setProperty("--weight", row.querySelector("dd").textContent);
    row.style.setProperty("--delay", index * 65 + "ms");
  });
  document.querySelectorAll(".reveal,.flow,.rubric,.product-preview,.feature,.evidence-lab").forEach(element => observer.observe(element));
  const rounds = [...document.querySelectorAll(".story li")];
  const hero = document.querySelector(".hero");
  const progress = document.querySelector(".progress");
  const preview = document.querySelector(".product-preview");
  const band = document.querySelector(".kinetic-band");
  let queued = false;
  function update() {
    queued = false;
    if (reduced.matches) return;
    headlines.forEach(heading => {
      const top = heading.getBoundingClientRect().top;
      heading.style.setProperty("--word-progress",Math.max(0,Math.min(1,(innerHeight*.95-top)/(innerHeight*.3))));
    });
    const current = Math.max(0, rounds.findLastIndex(item => item.getBoundingClientRect().top < innerHeight * .62));
    rounds.forEach((item, index) => item.classList.toggle("active", index === current));
    progress.style.setProperty("--progress", ((current + 1) / rounds.length * 100) + "%");
    hero.style.setProperty("--depth", Math.min(scrollY, hero.offsetHeight) * .12 + "px");
    preview.style.setProperty("--preview-shift", Math.max(0, 24 - scrollY * .12) + "px");
    const bandTop = band.getBoundingClientRect().top;
    const bandTravel = Math.max(0,Math.min(1,(innerHeight-bandTop)/(innerHeight*.42)));
    band.style.setProperty("--band-travel",bandTravel);
  }
  addEventListener("scroll", () => {
    if (!queued) { queued = true; requestAnimationFrame(update); }
  }, {passive: true});
  update();
  if (matchMedia("(pointer: fine)").matches) document.querySelectorAll(".magnetic").forEach(button => {
    button.addEventListener("pointermove", event => {
      if (reduced.matches) return;
      const bounds = button.getBoundingClientRect();
      button.style.transform = "translate(" + ((event.clientX - bounds.x - bounds.width/2)*.12) + "px," + ((event.clientY - bounds.y - bounds.height/2)*.18) + "px)";
    });
    button.addEventListener("pointerleave", () => button.style.transform = "");
  });
  if (matchMedia("(pointer: fine)").matches) {
    document.querySelectorAll(".cards article,.feature").forEach(card => {
      card.addEventListener("pointermove", event => {
        if (reduced.matches) return;
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--pointer-x", (event.clientX-rect.x)/rect.width*100+"%");
        card.style.setProperty("--pointer-y", (event.clientY-rect.y)/rect.height*100+"%");
      }, {passive:true});
    });
  }
}

const estimate = document.querySelector("#estimate");
if (estimate) {
  const value = document.querySelector("#estimate-value");
  const status = document.querySelector("#estimate-status");
  const source = document.querySelector("#estimate-source");
  const chart = document.querySelector("#estimate-bars");
  const demo = document.querySelector("#estimate-demo");
  const formatter = new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"});
  const sample = [97.2,98.4,97.8,99.1,98.7,97.5,98,99.6,98.9,99.1,100.2,99.7,
    100.6,101.9,101.3,100.4,101,100.8,99.7,100.2,101.1,102.3,101.5,102.1];
  let displayed;
  let frame;
  let busy = false;
  let sampleIndex = 0;
  let replayTimer;
  let onScreen = false;
  const bars = Array.from({length:24}, () => chart.appendChild(document.createElement("span")));
  function draw(points, label) {
    const target = points.at(-1);
    const low = Math.min(...points);
    const spread = Math.max(...points)-low || 1;
    bars.forEach((bar,index) => {
      bar.hidden = index >= points.length;
      if (!bar.hidden) bar.style.setProperty("--bar",(22+78*(points[index]-low)/spread)+"%");
    });
    chart.setAttribute("aria-label",label);
    cancelAnimationFrame(frame);
    if (displayed === undefined || reduced.matches) {
      displayed = target;
      value.textContent = formatter.format(target);
      return;
    }
    const from = displayed;
    const start = performance.now();
    function tick(now) {
      const progress = Math.min(1,(now-start)/450);
      displayed = from+(target-from)*(1-(1-progress)**3);
      value.textContent = formatter.format(displayed);
      if (progress<1) frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
  }
  async function refresh() {
    if (!onScreen || document.hidden || busy || replayTimer) return;
    busy = true;
    try {
      const end = Date.now()-60000;
      const range = new URLSearchParams({from_date:new Date(end-86400000).toISOString(),
        to_date:new Date(end).toISOString(),vs_currency:"usd"});
      const response = await fetch("/api/market/coins/solana/history?"+range,{signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw Error("Market history unavailable");
      const history = await response.json();
      const points = history.prices.filter(point=>Number.isFinite(point.value) && Number.isFinite(Date.parse(point.timestamp)))
        .sort((a,b)=>Date.parse(a.timestamp)-Date.parse(b.timestamp)).slice(-24);
      if (!points.length) throw Error("No observations");
      status.textContent = "LATEST SOL OBSERVATION";
      source.textContent = "CoinGecko · "+new Date(points.at(-1).timestamp).toLocaleString();
      demo.hidden = true;
      draw(points.map(point=>point.value),"Last "+points.length+" CoinGecko observations, shown on a relative scale");
    } catch {
      status.textContent = "MARKET DATA UNAVAILABLE";
      source.textContent = displayed === undefined ? "Retrying while this card is visible." : "Showing the last available observation. Refresh failed.";
      demo.hidden = false;
    } finally { busy = false; }
  }
  function replay() {
    if (!onScreen || document.hidden) return;
    const points = sample.map((_, index)=>sample[(index+sampleIndex)%sample.length]);
    if (!reduced.matches) sampleIndex = (sampleIndex+1)%sample.length;
    draw(points,"Illustrative sample prices, shown on a relative scale");
  }
  demo.addEventListener("click",()=>{
    if (replayTimer) {
      clearInterval(replayTimer);
      replayTimer = undefined;
      displayed = undefined;
      value.textContent = "—";
      status.textContent = "CONNECTING TO COINGECKO";
      source.textContent = "Waiting for a market observation.";
      demo.textContent = "Play sample";
      refresh();
      return;
    }
    status.textContent = "SAMPLE PLAYBACK";
    source.textContent = "Illustrative data · not a live quote.";
    demo.textContent = "Return to market data";
    replay();
    replayTimer = setInterval(replay,1500);
  });
  if ("IntersectionObserver" in window) new IntersectionObserver(([entry])=>{
    onScreen = entry.isIntersecting;
    refresh();
  }).observe(estimate);
  else {onScreen = true;refresh();}
  document.addEventListener("visibilitychange",refresh);
  setInterval(refresh,60000);
}
