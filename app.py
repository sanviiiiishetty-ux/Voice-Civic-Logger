import os, re, json, sqlite3, urllib.request
from datetime import datetime, timezone
from flask import Flask, jsonify, request, send_from_directory

DB = os.path.join(os.environ.get("DATA_DIR", "data"), "tickets.db")
app = Flask(__name__, static_folder="static")

CATS = {
    "Streetlight": r"street ?lights?|street ?lamps?|lamp ?posts?|light.{0,12}(out|off|not working|broken|fused)",
    "Pothole": r"pot ?holes?|road.{0,15}(damaged|broken|caved)|crater",
    "Water Leak": r"leak|burst|water.{0,20}(pipe|wast|flowing)|pipe",
    "Drainage": r"drain|sewage|sewer|manhole|waterlog|overflow|clogged",
    "Garbage": r"garbage|trash|waste|rubbish|dump|litter|dustbin|\bbins?\b",
}
URG = ("Low", "Medium", "High")
URG_HI = r"urgent|emergency|danger|accident|sparking|live wire|exposed wire|open manhole|flood|children|school|hospital|immediately|serious|critical"
URG_LO = r"not urgent|minor|small|no hurry|whenever"
DUR = r"\b((?:for|since|from)\s+(?:[\w']+\s+){0,2}?(?:minutes?|hours?|days?|nights?|weeks?|months?|yesterday|morning|evening))\b"
LOC1 = r"\b(?:near|opposite|opp\.?|beside|behind|next to|close to|outside|around)\s+(.+)"
LOC2 = r"\b(?:at|on|in|by)\s+(.+)"
VAGUE = r"^(the |my |our |this )?(front of (my |our |the )?)?(house|home|area|place|here|there|nearby|main road|road|street|colony|locality|side|location|city|me)$"
CHANGE = r"\b(?:change|set|update|make|correct|replace)\s+(?:the\s+)?(location|landmark|place|address|category|issue|type|urgency|priority|description|duration)\s+(?:to|as|with)\s+(.+)"
SMALL = {"the", "of", "near", "opposite", "beside", "behind", "next", "to", "by", "at", "on", "in", "and", "opp", "close"}


def cap(s):
    return " ".join(w.lower() if i and w.lower() in SMALL else w[:1].upper() + w[1:] for i, w in enumerate(s.split()))


def tidy(s):
    s = (s or "").strip(" ,.;!?")
    return None if not s or re.match(VAGUE, s.lower()) else s


def clean_loc(s):
    return tidy(re.split(DUR + r"|[,.;!?]|\b(?:but|which|that|where|because)\b", s, maxsplit=1, flags=re.I)[0])


def rules(t):
    low, out = t.lower(), {}
    out["category"] = next((c for c, p in CATS.items() if re.search(p, low)), None)
    for p in (LOC1, LOC2):
        m = re.search(p, t, re.I)
        if m:
            loc = clean_loc(m.group(1))
            out["location"], out["vague"] = (cap(loc), False) if loc else (None, True)
            break
    m = re.search(DUR, low)
    out["duration"] = m.group(1) if m else None
    out["urgency"] = "Low" if re.search(URG_LO, low) else "High" if re.search(URG_HI, low) else "Medium"
    return out


def llm_extract(text):
    """Optional: only runs when ANTHROPIC_API_KEY is set. Any failure falls back to rules."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        return None
    try:
        prompt = ("Extract a civic issue from this spoken report from India. Reply with ONLY JSON: "
                  '{"category": "Streetlight|Pothole|Water Leak|Drainage|Garbage" or null, '
                  '"location": area/landmark string or null if vague like "my house", '
                  '"duration": string or null, "urgency": "Low|Medium|High"}. Report: ' + text)
        body = json.dumps({"model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5-20250929"), "max_tokens": 300,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", body, {
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=6) as r:
            out = json.load(r)["content"][0]["text"]
        return json.loads(re.search(r"\{.*\}", out, re.S).group(0))
    except Exception:
        return None


def extract(t):
    out, j = rules(t), llm_extract(t)
    if isinstance(j, dict):
        if j.get("category") in CATS:
            out["category"] = j["category"]
        loc = j.get("location")
        if isinstance(loc, str) and tidy(loc):
            out["location"], out["vague"] = cap(tidy(loc)), False
        if isinstance(j.get("duration"), str) and j["duration"].strip():
            out["duration"] = j["duration"].strip()
        if j.get("urgency") in URG:
            out["urgency"] = j["urgency"]
    return out


def interpret(text, draft, stage):
    """Returns (intent, draft, vague). intent: report | confirm | cancel | unclear."""
    t, low, vague = text.strip(), text.strip().lower(), False
    base = dict(draft) if isinstance(draft, dict) else {}
    d = dict(base)
    if re.search(r"\b(cancel|discard|abort|never ?mind|forget it|start over)\b", low):
        return "cancel", {}, False
    if stage == "confirm" and "change" not in low and re.match(
            r"(yes|yeah|yep|yup|confirm|confirmed|submit|correct|ok|okay|go ahead|looks good|that'?s (right|correct))\b", low):
        return "confirm", d, False
    m = re.search(CHANGE, t, re.I)
    if m:
        f, v = m.group(1).lower(), m.group(2).strip(" .,")
        if f in ("location", "landmark", "place", "address"):
            loc = tidy(v)
            if loc:
                d["location"] = cap(loc)
            else:
                vague = True
        elif f in ("category", "issue", "type"):
            c = next((k for k, p in CATS.items() if re.search(p, v.lower())), None)
            if c:
                d["category"] = c
        elif f in ("urgency", "priority"):
            u = next((x for x in URG if x.lower() in v.lower()), None) or ("High" if re.search(URG_HI, v.lower()) else None)
            if u:
                d["urgency"] = u
        elif f == "duration":
            d["duration"] = v
        else:
            d["description"] = v
    else:
        if stage == "need_location":
            loc = tidy(re.sub(r"^(it'?s|it is|its|the location is|location is|that'?s|at|near|in)\s+", "", t, flags=re.I))
            if loc:
                d["location"] = cap(loc)
            else:
                vague = True
        else:
            ex = extract(t)
            vague = ex.pop("vague", False)
            for k, v in ex.items():
                if v and (k != "urgency" or v != "Medium" or "urgency" not in d):
                    d[k] = v
        if stage != "confirm":
            d["description"] = (d.get("description", "") + " " + t).strip()
    d.setdefault("urgency", "Medium")
    if stage == "confirm" and d == base:
        return "unclear", d, vague
    return "report", d, vague


def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS tickets(n INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, location TEXT,
                 description TEXT, duration TEXT, urgency TEXT, status TEXT, created_at TEXT)""")
    return c


def row(r):
    return {"id": f"CIV-{r['n']:05d}", "category": r["category"], "location": r["location"],
            "description": r["description"], "duration": r["duration"], "urgency": r["urgency"],
            "status": r["status"], "created_at": r["created_at"]}


@app.get("/")
def home():
    return send_from_directory("static", "index.html")


@app.get("/api/status")
def status():
    k = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    return jsonify(llm="key set (LLM-assisted parsing on)" if k else "key not set (using built-in rules)", llm_set=k)


@app.post("/api/interpret")
def api_interpret():
    j = request.get_json(silent=True) or {}
    intent, d, vague = interpret(str(j.get("text", ""))[:500], j.get("draft"), str(j.get("stage", "idle")))
    return jsonify(intent=intent, draft=d, vague=vague)


@app.get("/api/tickets")
def list_tickets():
    with db() as c:
        rows = c.execute("SELECT * FROM tickets ORDER BY n DESC LIMIT 50").fetchall()
    return jsonify([row(r) for r in rows])


@app.post("/api/tickets")
def create_ticket():
    d = (request.get_json(silent=True) or {}).get("draft") or {}
    if d.get("category") not in CATS or not str(d.get("location", "")).strip():
        return jsonify(error="category and location are required"), 400
    urgency = d.get("urgency") if d.get("urgency") in URG else "Medium"
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db() as c:
        cur = c.execute("INSERT INTO tickets(category,location,description,duration,urgency,status,created_at) VALUES(?,?,?,?,?,?,?)",
                        (d["category"], str(d["location"])[:200], str(d.get("description", ""))[:500],
                         str(d.get("duration") or "")[:80], urgency, "Submitted", ts))
        r = c.execute("SELECT * FROM tickets WHERE n=?", (cur.lastrowid,)).fetchone()
    return jsonify(row(r)), 201


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
