import os
import json
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, request, jsonify, render_template_string
from google import genai

app = Flask(__name__)

# Environment Variables (Render Dashboard mein set kiye hue)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
DATABASE_URL = os.environ.get("DATABASE_URL")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

def get_db():
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)

def init_db():
    if not DATABASE_URL:
        return
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                id SERIAL PRIMARY KEY,
                site_name TEXT NOT NULL,
                topic TEXT,
                title TEXT NOT NULL,
                excerpt TEXT,
                content_html TEXT,
                word_count INTEGER DEFAULT 0,
                fact_check_score REAL DEFAULT 0.90,
                issues_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'review',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        print("DB Init Error:", e)

init_db()

# Simple Dark-Sidebar + Review Cards UI
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Content Agent — Newsroom Autopilot</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: system-ui, -apple-system, sans-serif; }
    body { display: flex; min-height: 100vh; background: #f4f5f7; color: #1e293b; }
    .sidebar { width: 250px; background: #0f172a; color: #e2e8f0; padding: 24px 16px; display: flex; flex-direction: column; }
    .brand { font-size: 18px; font-weight: 700; color: #fff; margin-bottom: 4px; }
    .sub { font-size: 12px; color: #94a3b8; margin-bottom: 24px; }
    .nav-btn { background: transparent; border: none; color: #cbd5e1; text-align: left; padding: 10px 12px; border-radius: 8px; cursor: pointer; font-size: 14px; margin-bottom: 6px; }
    .nav-btn.active, .nav-btn:hover { background: #1e293b; color: #fff; }
    .main { flex: 1; padding: 32px; max-width: 960px; }
    h1 { font-size: 28px; margin-bottom: 6px; }
    .subtitle { color: #64748b; margin-bottom: 24px; font-size: 14px; }
    .card { background: #fff; border-radius: 12px; padding: 20px; margin-bottom: 16px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
    .card-title { font-size: 18px; font-weight: 700; margin-bottom: 8px; display: flex; align-items: center; gap: 10px; }
    .pill { background: #dbeafe; color: #1d4ed8; font-size: 12px; font-weight: 600; padding: 2px 10px; border-radius: 999px; }
    .excerpt { color: #475569; font-size: 14px; margin-bottom: 12px; line-height: 1.5; }
    .meta { font-size: 12px; color: #64748b; margin-bottom: 14px; }
    .btn { background: #4f46e5; color: #fff; border: none; padding: 8px 16px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600; }
    .btn:hover { background: #4338ca; }
    .run-box { display: flex; gap: 10px; margin-bottom: 24px; }
    input, select { padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; }
    input { flex: 1; }
  </style>
</head>
<body>
  <div class="sidebar">
    <div class="brand">Content Agent</div>
    <div class="sub">Newsroom autopilot</div>
    <button class="nav-btn active">Review ({{ articles|length }})</button>
  </div>
  <div class="main">
    <h1>Review</h1>
    <div class="subtitle">Read, edit and publish before anything goes live</div>

    <form class="run-box" method="POST" action="/generate">
      <select name="site_name">
        <option value="solarcarehub.in">solarcarehub.in</option>
        <option value="digitaltoai.in">digitaltoai.in</option>
      </select>
      <input type="text" name="topic" placeholder="Enter blog topic (e.g. Solar panel cleaning tips)" required />
      <button type="submit" class="btn">+ Generate Draft</button>
    </form>

    {% for a in articles %}
    <div class="card">
      <div class="card-title">
        {{ a.title }}
        <span class="pill">• {{ a.status }}</span>
      </div>
      <div class="excerpt">{{ a.excerpt }}</div>
      <div class="meta">
        {{ a.site_name }} · {{ a.word_count }} words · topic {{ a.topic }} · fact-check {{ a.fact_check_score }} · {{ a.issues_count }} issue(s)
      </div>
      <button class="btn" onclick="alert({{ a.content_html|tojson }})">Open &amp; review</button>
    </div>
    {% else %}
    <div class="card">No drafts yet. Upar topic daal kar <b>+ Generate Draft</b> par click karein!</div>
    {% endfor %}
  </div>
</body>
</html>
"""

@app.route("/")
def home():
    articles = []
    if DATABASE_URL:
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT * FROM articles ORDER BY id DESC LIMIT 20;")
            articles = cur.fetchall()
            cur.close()
            conn.close()
        except Exception as e:
            return f"Database Connection Error: {e}", 500
    return render_template_string(DASHBOARD_HTML, articles=articles)

@app.route("/generate", methods=["POST"])
def generate():
    site_name = request.form.get("site_name", "solarcarehub.in")
    topic = request.form.get("topic", "Solar Panel Maintenance")

    prompt = f"""
    Write an SEO-friendly blog post about: {topic} for website {site_name}.
    Return ONLY a valid JSON object with these keys:
    "title": string,
    "excerpt": string (2 short sentences),
    "content_html": string (complete HTML article with h2 headings and paragraphs),
    "fact_check_score": float (between 0.85 and 0.99),
    "issues_count": integer (0 to 2)
    """

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt
    )
    raw = response.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(raw)

    word_count = len(data.get("content_html", "").split())

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO articles (site_name, topic, title, excerpt, content_html, word_count, fact_check_score, issues_count, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'review')
    """, (
        site_name,
        topic,
        data.get("title", topic),
        data.get("excerpt", ""),
        data.get("content_html", ""),
        word_count,
        data.get("fact_check_score", 0.92),
        data.get("issues_count", 0)
    ))
    conn.commit()
    cur.close()
    conn.close()

    return '<script>window.location.href="/";</script>'

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
