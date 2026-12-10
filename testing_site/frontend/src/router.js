// Hash routes: #/  #/rules  #/s/<session>  #/s/<session>/<run>/<tab>
export function parseHash() {
  const parts = window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] === "rules") return { page: "rules" };
  if (parts[0] === "s" && parts[1]) {
    return { page: "session", sessionId: parts[1], runId: parts[2] || null, tab: parts[3] || "overview" };
  }
  return { page: "sessions" };
}

export function go(route) {
  if (route.page === "rules") window.location.hash = "#/rules";
  else if (route.page === "session") {
    const bits = ["s", route.sessionId];
    if (route.runId) bits.push(route.runId, route.tab || "overview");
    window.location.hash = `#/${bits.join("/")}`;
  } else window.location.hash = "#/";
}
