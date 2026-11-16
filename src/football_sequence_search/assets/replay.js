/* SVG uses source coordinates directly: y=0 is at the top of the pitch. */

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, Number.isFinite(value) ? value : low));
}

function validPoint(point) {
  return Array.isArray(point) && point.length >= 2 &&
    Number.isFinite(point[0]) && Number.isFinite(point[1]) &&
    point[0] >= 0 && point[0] <= 120 && point[1] >= 0 && point[1] <= 80;
}

function interpolate(start, end, alpha) {
  return [start[0] + (end[0] - start[0]) * alpha, start[1] + (end[1] - start[1]) * alpha];
}

export function stateAt(timeline, timeMs) {
  const segments = timeline.segments || [];
  const duration = Math.max(0, timeline.playback_duration_ms || 0);
  const time = clamp(timeMs, 0, duration);
  if (!segments.length) return { time_ms: time, segment_index: -1, segment: null, alpha: 0, ball: null, players: [], paths: [] };
  let selected = segments.findIndex(segment => time < segment.end_ms);
  if (selected < 0) selected = segments.length - 1;
  const identities = new Map((timeline.players || []).map(player => [player.id, player]));
  const known = new Map();
  const paths = [];
  let ball = null;
  let activePlayer = null;
  let alpha = 0;
  for (let index = 0; index <= selected; index += 1) {
    const segment = segments[index];
    if (segment.reset_before || segment.kind === "jump") {
      known.clear();
      ball = null;
    }
    const complete = index < selected || time >= duration;
    alpha = complete ? 1 : clamp((time - segment.start_ms) / Math.max(1, segment.play_duration_ms), 0, 1);
    if (segment.instant) alpha = 1;
    const actor = segment.player_id;
    activePlayer = null;
    if (segment.kind === "motion" && segment.team_id === timeline.target_team_id &&
        ["Pass", "Carry", "Shot"].includes(segment.type_name) && validPoint(segment.start) && validPoint(segment.end)) {
      const position = interpolate(segment.start, segment.end, alpha);
      const carried = segment.type_name === "Carry";
      if (actor !== null && actor !== undefined) {
        known.set(actor, carried ? position : segment.start.slice(0, 2));
        if (index === selected) activePlayer = actor;
      }
      ball = { position, carrier_id: carried ? actor : null, last_known: false };
      paths.push({
        event_index: segment.event_index, start: segment.start.slice(0, 2), end: position,
        color: identities.get(actor)?.color || "#4e775c", matched: segment.matched_step !== null,
        current: index === selected,
      });
    } else if (segment.kind === "motion") {
      known.clear();
      ball = null;
    } else if (segment.kind === "cue" && segment.team_id === timeline.target_team_id &&
               validPoint(segment.observed_position)) {
      const position = segment.observed_position.slice(0, 2);
      const confirmedActor = segment.ownership_confirmed === true && actor !== null && actor !== undefined ? actor : null;
      if (confirmedActor !== null) {
        known.set(confirmedActor, position);
        if (index === selected) activePlayer = confirmedActor;
      }
      ball = { position, carrier_id: confirmedActor, last_known: false };
    } else if (segment.kind === "cue" && ball) {
      ball = { ...ball, position: ball.position.slice(), last_known: true };
    }
  }
  const players = [...known].map(([id, position]) => ({
    id, name: identities.get(id)?.name || String(id), color: identities.get(id)?.color || "#4e775c",
    position: position.slice(), active: id === activePlayer, last_known: id !== activePlayer,
  })).sort((first, second) => first.id - second.id);
  return { time_ms: time, segment_index: selected, segment: segments[selected], alpha, ball, players, paths };
}

export function createPlaybackClock(durationMs) {
  const duration = Math.max(0, durationMs || 0);
  let position = 0, anchor = 0, speed = 1, playing = false;
  function value(now) { return clamp(position + (playing ? Math.max(0, now - anchor) * speed : 0), 0, duration); }
  return {
    getTime: value,
    isPlaying: () => playing,
    getSpeed: () => speed,
    play(now) { if (value(now) >= duration) position = 0; else position = value(now); anchor = now; playing = duration > 0; },
    pause(now) { position = value(now); anchor = now; playing = false; },
    seek(next, now) { position = clamp(next, 0, duration); anchor = now; },
    setSpeed(next, now) { position = value(now); anchor = now; speed = [0.5, 1, 2].includes(next) ? next : 1; },
  };
}

const SVG_NS = "http://www.w3.org/2000/svg";
function svgNode(name, attributes = {}) {
  const element = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
  return element;
}

function renderField(group) {
  group.replaceChildren();
  group.appendChild(svgNode("rect", { x: 0, y: 0, width: 120, height: 80, fill: "#0c2e32" }));
  for (let stripe = 0; stripe < 10; stripe += 2) {
    group.appendChild(svgNode("rect", { x: stripe * 12, y: 0, width: 12, height: 80, fill: "#103439" }));
  }
  const fieldLine = { fill: "none", stroke: "#c4dce4", "stroke-width": 0.24, opacity: 0.7 };
  for (const [x, y, width, height] of [[0,0,120,80],[0,18,18,44],[102,18,18,44],[0,30,6,20],[114,30,6,20]]) {
    group.appendChild(svgNode("rect", { x, y, width, height, ...fieldLine }));
  }
  group.appendChild(svgNode("line", { x1: 60, x2: 60, y1: 0, y2: 80, ...fieldLine }));
  group.appendChild(svgNode("circle", { cx: 60, cy: 40, r: 10, ...fieldLine }));
  group.appendChild(svgNode("path", { d: "M18,32 A10,10 0 0 1 18,48 M102,48 A10,10 0 0 1 102,32", ...fieldLine }));
  for (const x of [12,60,108]) group.appendChild(svgNode("circle", { cx: x, cy: 40, r: 0.3, fill: "#d7e7f2", opacity: 0.8 }));
  for (const x of [0,120]) group.appendChild(svgNode("line", { x1: x, x2: x, y1: 36, y2: 44, stroke: "#edf4ff", "stroke-width": 0.65 }));
}

function shortName(name) { return name.length > 25 ? name.slice(0, 23) + "…" : name; }

export default function mountReplay(component) {
  const timeline = component.data;
  const root = component.parentElement.querySelector("[data-replay-root]");
  if (!root || !timeline) return () => {};
  root.__replayCleanup?.();
  root.dataset.disposed = "false";
  root.dataset.timelineId = timeline.timeline_id || "";
  const $ = selector => root.querySelector(selector);
  const abort = new AbortController();
  const clock = createPlaybackClock(timeline.playback_duration_ms);
  const segments = timeline.segments || [];
  const source = timeline.source_result || {};
  let raf = null, disposed = false, lastSelected = -1;
  const now = () => performance.now();
  const listen = (element, name, handler) => element.addEventListener(name, handler, { signal: abort.signal });
  $("[data-title]").textContent = "Pitch view";
  const sourceSpan = Number.isFinite(timeline.source_span_ms) ? `${(timeline.source_span_ms / 1000).toFixed(3)} s` : "unknown";
  const period = ({ 1: "First half", 2: "Second half", 3: "Extra time, first half", 4: "Extra time, second half", 5: "Penalty shootout" })[source.period] || `Period ${source.period ?? "—"}`;
  $("[data-meta]").textContent = `${source.home_team || "—"} vs ${source.away_team || "—"} · Target: ${source.target_team_name || "—"} · Group #${source.possession ?? "—"} · Source span ${sourceSpan}`;
  $("[data-meta]").title = `${period}. Source span measures the original event timestamps. Playback includes sequential actions and reading holds, so the two durations may differ.`;
  $("[data-event-count]").textContent = `${segments.length} source event${segments.length === 1 ? "" : "s"}`;
  $("[data-seek]").max = String(Math.max(1, timeline.playback_duration_ms || 0));
  renderField($("[data-field]"));
  const list = $("[data-events]");
  list.replaceChildren();
  const rows = segments.map((segment, index) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "event-button" + (segment.matched_step !== null ? " is-matched" : "");
    button.dataset.eventIndex = String(segment.event_index);
    button.setAttribute("aria-label", `Jump to event ${segment.event_index}`);
    const order = document.createElement("span"); order.className = "event-order"; order.textContent = String(index + 1).padStart(2, "0"); order.setAttribute("aria-hidden", "true");
    const content = document.createElement("div"); content.className = "event-content";
    const title = document.createElement("div"); title.className = "event-title";
    const text = document.createElement("span"); text.textContent = `${segment.type_name} · #${segment.event_index}`; title.appendChild(text);
    if (segment.matched_step !== null) { const pill = document.createElement("span"); pill.className = "step-pill"; pill.textContent = `Step ${segment.matched_step}`; title.appendChild(pill); }
    const player = document.createElement("div"); player.className = "event-player"; player.textContent = segment.player_name || segment.team_name || "Source event";
    const time = document.createElement("div"); time.className = "event-time"; time.textContent = `${segment.source_timestamp || "—"}${segment.outcome_name ? " · " + segment.outcome_name : ""}`;
    content.append(title, player, time); button.append(order, content); item.appendChild(button); list.appendChild(item);
    listen(button, "click", () => { stop(); clock.seek(segment.start_ms, now()); render(); });
    return button;
  });
  const noteList = $("[data-notices]");
  noteList.replaceChildren();
  for (const note of timeline.notices || []) { const li = document.createElement("li"); li.textContent = note; noteList.appendChild(li); }
  if (!noteList.childElementCount) { const li = document.createElement("li"); li.textContent = "No additional data notes for this replay."; noteList.appendChild(li); }

  function stop() {
    clock.pause(now());
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
  }

  function render() {
    if (disposed) return;
    const state = stateAt(timeline, clock.getTime(now()));
    const segment = state.segment;
    root.dataset.playing = String(clock.isPlaying());
    root.dataset.currentEvent = segment ? String(segment.event_index) : "";
    root.dataset.currentSegment = String(state.segment_index);
    root.dataset.playbackMs = state.time_ms.toFixed(3);
    const play = $("[data-play]");
    play.textContent = clock.isPlaying() ? "Ⅱ Pause" : "▶ Play";
    play.setAttribute("aria-label", clock.isPlaying() ? "Pause replay" : "Play replay");
    play.setAttribute("aria-pressed", String(clock.isPlaying()));
    $("[data-seek]").value = String(Math.round(state.time_ms));
    $("[data-clock]").textContent = `${(state.time_ms / 1000).toFixed(2)} / ${((timeline.playback_duration_ms || 0) / 1000).toFixed(2)} s`;
    $("[data-source-time]").textContent = `Source event time: ${segment?.source_timestamp || "—"}`;
    $("[data-timing]").textContent = segment ? `${segment.timing_source === "recorded" ? "Recorded duration" : segment.timing_source === "estimated" ? "Illustrative duration · source missing" : segment.timing_source === "zero_hold" ? "Instant action + reading hold" : "Event cue"}` : "";
    $("[data-current-notice]").textContent = (segment?.notices || []).join(" ");
    const paths = $("[data-paths]"); paths.replaceChildren();
    for (const path of state.paths) {
      const line = svgNode("line", { x1: path.start[0], y1: path.start[1], x2: path.end[0], y2: path.end[1],
        stroke: path.current ? "#69e3c0" : path.color, "stroke-width": path.current ? 0.72 : 0.42, opacity: path.current ? 1 : path.matched ? 0.58 : 0.32,
        "stroke-linecap": "round", "data-event-index": path.event_index });
      paths.appendChild(line);
    }
    const players = $("[data-players]"); players.replaceChildren();
    for (const player of state.players) {
      const group = svgNode("g", { transform: `translate(${player.position[0]} ${player.position[1]})`,
        opacity: player.last_known ? 0.72 : 1, "data-player-id": player.id,
        "data-x": player.position[0], "data-y": player.position[1], "data-last-known": String(player.last_known) });
      if (player.active) group.appendChild(svgNode("circle", { r: 2.65, fill: "none", stroke: "#69e3c0", "stroke-width": 0.25, opacity: 0.9 }));
      group.appendChild(svgNode("circle", { r: player.active ? 2 : 1.65, fill: player.color, stroke: "#edf4ff", "stroke-width": 0.3 }));
      const title = svgNode("title"); title.textContent = `${player.name}${player.last_known ? " · last known position" : ""}`; group.appendChild(title);
      const anchor = player.position[0] > 95 ? "end" : player.position[0] < 20 ? "start" : "middle";
      const label = svgNode("text", { x: 0, y: player.position[1] < 6 ? 4.5 : -3.3,
        "text-anchor": anchor, fill: "#edf4ff", "font-size": player.active ? 3.1 : 2.9,
        "font-weight": player.active ? 650 : 500, stroke: "#0b252c", "stroke-width": 0.65, "paint-order": "stroke" });
      label.textContent = shortName(player.name); group.appendChild(label); players.appendChild(group);
    }
    const ball = $("[data-ball]");
    root.dataset.ballVisible = String(state.ball !== null);
    if (state.ball) {
      const [x, y] = state.ball.position;
      ball.setAttribute("transform", `translate(${x} ${y})`);
      ball.setAttribute("visibility", "visible");
      ball.setAttribute("opacity", state.ball.last_known ? "0.55" : "1");
      root.dataset.ballX = String(x); root.dataset.ballY = String(y);
    } else {
      ball.setAttribute("visibility", "hidden"); delete root.dataset.ballX; delete root.dataset.ballY;
    }
    rows.forEach((row, index) => {
      const current = index === state.segment_index;
      row.classList.toggle("is-current", current);
      if (current) row.setAttribute("aria-current", "step"); else row.removeAttribute("aria-current");
    });
    if (state.segment_index !== lastSelected) {
      const row = rows[state.segment_index];
      if (row && list.scrollHeight > list.clientHeight) {
        // Keep the active row visible inside this list only. scrollIntoView
        // can also move the page and dismiss an open Streamlit selector.
        const rowBounds = row.getBoundingClientRect();
        const listBounds = list.getBoundingClientRect();
        if (rowBounds.top < listBounds.top) {
          list.scrollTop += rowBounds.top - listBounds.top;
        } else if (rowBounds.bottom > listBounds.bottom) {
          list.scrollTop += rowBounds.bottom - listBounds.bottom;
        }
      }
      lastSelected = state.segment_index;
    }
  }

  function tick() {
    if (disposed || !clock.isPlaying()) return;
    if (clock.getTime(now()) >= (timeline.playback_duration_ms || 0)) clock.pause(now());
    render();
    if (clock.isPlaying()) raf = requestAnimationFrame(tick); else raf = null;
  }

  listen($("[data-play]"), "click", () => {
    if (clock.isPlaying()) stop(); else { clock.play(now()); if (raf === null) raf = requestAnimationFrame(tick); }
    render();
  });
  listen($("[data-restart]"), "click", () => { stop(); clock.seek(0, now()); render(); });
  listen($("[data-previous]"), "click", () => {
    const state = stateAt(timeline, clock.getTime(now())); stop();
    clock.seek(segments[Math.max(0, state.segment_index - 1)]?.start_ms || 0, now()); render();
  });
  listen($("[data-next]"), "click", () => {
    const state = stateAt(timeline, clock.getTime(now())); stop();
    clock.seek(segments[state.segment_index + 1]?.start_ms ?? timeline.playback_duration_ms, now()); render();
  });
  listen($("[data-seek]"), "input", event => { stop(); clock.seek(Number(event.target.value), now()); render(); });
  listen($("[data-speed]"), "change", event => { clock.setSpeed(Number(event.target.value), now()); render(); });

  function cleanup() {
    disposed = true;
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
    abort.abort();
    root.dataset.disposed = "true";
    if (root.__replayCleanup === cleanup) delete root.__replayCleanup;
  }
  root.__replayCleanup = cleanup;
  render();
  return cleanup;
}
