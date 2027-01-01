import os
import json
import re
import urllib.parse
import requests
import feedparser
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, request, jsonify, render_template_string
from google import genai

app = Flask(__name__)

# Environment Variables
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
DATABASE_URL = os.environ.get("DATABASE_URL")
CRON_SECRET = os.environ.get("CRON_SECRET", "ghs9_secret_key")

WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "https://solarcarehub.in/webhook_blog.php")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "solarcare_secret_2027")
INDEXNOW_KEY = os.environ.get("INDEXNOW_KEY", "")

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
        extra_cols = [
            ("meta_title", "TEXT"),
            ("meta_description", "TEXT"),
            ("slug", "TEXT"),
            ("focus_keyword", "TEXT"),
            ("feature_image", "TEXT"),
            ("schema_json", "TEXT"),
            ("issues_note", "TEXT"),
            ("published_url", "TEXT"),
            ("indexing_status", "TEXT DEFAULT 'pending'")
        ]
        for col, col_type in extra_cols:
            cur.execute(f"ALTER TABLE articles ADD COLUMN IF NOT EXISTS {col} {col_type};")
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        print("DB Init Error:", e)

init_db()

def build_image_url(prompt_text):
    safe = urllib.parse.quote(prompt_text.strip()[:180])
    return f"https://image.pollinations.ai/prompt/{safe}?width=1200&height=630&nologo=true"

def fetch_latest_topic(niche_query):
    try:
        url = f"https://news.google.com/rss/search?q={requests.utils.quote(niche_query)}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
        if feed.entries:
            return feed.entries[0].title
    except Exception as e:
        print("RSS Error:", e)
    return "Solar panel cleaning tips and maintenance in India"

def ping_indexnow(page_url):
    if not INDEXNOW_KEY:
        return "sitemap_updated"
    try:
        endpoint = f"https://api.indexnow.org/indexnow?url={requests.utils.quote(page_url)}&key={INDEXNOW_KEY}"
        r = requests.get(endpoint, timeout=10)
        if r.status_code in (200, 202):
            return "sitemap + indexnow_ok"
        return f"sitemap_ok (indexnow {r.status_code})"
    except Exception:
        return "sitemap_ok (indexnow err)"

def generate_article(site_name, topic):
    prompt = f"""
    You are an expert SEO, AEO (Answer Engine Optimization), and GEO (Generative Engine Optimization) writer for Solar Care Hub ({site_name}), a solar panel cleaning and maintenance service in Agra, Uttar Pradesh, India.
    Write a comprehensive, in-depth, fact-checked blog post of AT LEAST 1250 words on the topic: '{topic}'.

    STRICT REQUIREMENTS:
    1. Word Count: Minimum 1250 words (rich, practical, India/Agra climate context, dust/smog impact, efficiency numbers, ₹500 starting pricing reference where relevant).
    2. AEO Format: Start with a `<div class="answer-box">` giving a crisp 2-3 sentence direct answer.
    3. GEO & SEO Structure: Use proper `<h2>`, `<h3>`, bullet lists, comparison table if helpful, and a 5-question FAQ section at the end.
    4. Internal Links: Naturally embed at least 4 contextual internal anchor links (`<a>`) inside the paragraphs pointing to:
       - `https://solarcarehub.in/`
       - `https://solarcarehub.in/residential-solar-cleaning.html`
       - `https://solarcarehub.in/commercial-solar-cleaning.html`
       - `https://solarcarehub.in/solar-maintenance.html`
       - `https://solarcarehub.in/contact.html`
    5. Image Prompts: Provide descriptive image prompts (NO URLs) for 1 featured image and 2 in-article images so our code can generate them.
    6. Place the markers `[[IMAGE_1]]` and `[[IMAGE_2]]` inside `content_html` at natural section breaks where the 2 in-article images should appear.

    Return ONLY a valid JSON object with these exact keys:
    {{
      "title": "Catchy SEO Title",
      "meta_title": "Max 60 chars SEO title",
      "meta_description": "Max 155 chars meta description with CTA",
      "slug": "short-seo-url-slug",
      "focus_keyword": "primary keyword",
      "excerpt": "2 short sentences summary for review card",
      "feature_image_prompt": "Detailed realistic photo prompt of clean rooftop solar panels in Agra India sunny day",
      "image_1_prompt": "Detailed realistic photo prompt relevant to first half of article",
      "image_2_prompt": "Detailed realistic photo prompt relevant to second half of article",
      "content_html": "Complete 1250+ word HTML article containing answer-box, internal links, [[IMAGE_1]], [[IMAGE_2]], tables/lists, and FAQ section.",
      "schema_json": "Valid FAQPage JSON-LD string",
      "fact_check_score": 0.95,
      "issues_count": 0,
      "issues_note": "Brief note of anything human editor should double-check"
    }}
    """
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt
    )
    raw = response.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(raw)

    feature_img_url = build_image_url(data.get("feature_image_prompt", f"rooftop solar panel cleaning in Agra India {topic}"))
    img1_url = build_image_url(data.get("image_1_prompt", f"solar technician cleaning dusty solar panels India"))
    img2_url = build_image_url(data.get("image_2_prompt", f"high efficiency sparkling clean solar panels bright sunlight"))

    content_html = data.get("content_html", "")
    img1_tag = f'<figure><img src="{img1_url}" alt="{data.get("focus_keyword", "Solar Panel Cleaning")} step" loading="lazy" /></figure>'
    img2_tag = f'<figure><img src="{img2_url}" alt="{data.get("title", "Solar Maintenance")} guide" loading="lazy" /></figure>'

    if "[[IMAGE_1]]" in content_html:
        content_html = content_html.replace("[[IMAGE_1]]", img1_tag)
    else:
        content_html = content_html.replace("</h2>", f"</h2>\n{img1_tag}", 1)

    if "[[IMAGE_2]]" in content_html:
        content_html = content_html.replace("[[IMAGE_2]]", img2_tag)
    else:
        content_html = content_html + f"\n{img2_tag}"

    word_count = len(re.sub(r"<[^>]+>", " ", content_html).split())

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO articles (
            site_name, topic, title, meta_title, meta_description, slug,
            focus_keyword, feature_image, excerpt, content_html, schema_json,
            word_count, fact_check_score, issues_count, issues_note, status
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'review')
    """, (
        site_name, topic, data.get("title", topic), data.get("meta_title", ""),
        data.get("meta_description", ""), data.get("slug", ""),
        data.get("focus_keyword", ""), feature_img_url, data.get("excerpt", ""),
        content_html, json.dumps(data.get("schema_json", "")),
        word_count, data.get("fact_check_score", 0.94),
        data.get("issues_count", 0), data.get("issues_note", "")
    ))
    conn.commit()
    cur.close()
    conn.close()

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
    .nav-btn { background: transparent; border: none; color: #cbd5e1; text-align: left; padding: 10px 12px; border-radius: 8px; cursor: pointer; font-size: 14px; margin-bottom: 6px; text-decoration: none; display: block; }
    .nav-btn.active, .nav-btn:hover { background: #1e293b; color: #fff; }
    .main { flex: 1; padding: 32px; max-width: 980px; }
    h1 { font-size: 28px; margin-bottom: 6px; }
    .subtitle { color: #64748b; margin-bottom: 24px; font-size: 14px; }
    .card { background: #fff; border-radius: 12px; padding: 20px; margin-bottom: 16px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); display: flex; gap: 16px; align-items: flex-start; }
    .thumb { width: 150px; height: 95px; object-fit: cover; border-radius: 8px; flex-shrink: 0; background: #e2e8f0; }
    .card-body { flex: 1; }
    .card-title { font-size: 18px; font-weight: 700; margin-bottom: 6px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .pill { background: #dbeafe; color: #1d4ed8; font-size: 12px; font-weight: 600; padding: 2px 10px; border-radius: 999px; }
    .pill.published { background: #dcfce7; color: #166534; }
    .excerpt { color: #475569; font-size: 14px; margin-bottom: 10px; line-height: 1.5; }
    .meta { font-size: 12px; color: #64748b; margin-bottom: 12px; }
    .btn { background: #4f46e5; color: #fff; border: none; padding: 8px 16px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600; text-decoration: none; display: inline-block; }
    .btn:hover { background: #4338ca; }
    .btn-green { background: #16a34a; }
    .btn-red { background: #dc2626; }
    .run-box { display: flex; gap: 10px; margin-bottom: 20px; flex-wrap: wrap; }
    input, select, textarea { padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; width: 100%; }
    .modal { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.55); align-items: center; justify-content: center; padding: 20px; }
    .modal-content { background: #fff; border-radius: 12px; padding: 24px; max-width: 820px; width: 100%; max-height: 92vh; overflow-y: auto; }
    label { display: block; font-size: 12px; font-weight: 600; color: #475569; margin: 10px 0 4px; }
  </style>
</head>
<body>
  <div class="sidebar">
    <div class="brand">Content Agent</div>
    <div class="sub">Newsroom autopilot</div>
    <a class="nav-btn active" href="/">Review ({{ review_count }})</a>
    <a class="nav-btn" href="/auto-find?site=solarcarehub.in&niche=solar+panel+cleaning+India">+ Auto Find Topic</a>
  </div>
  <div class="main">
    <h1>Review</h1>
    <div class="subtitle">1200+ words · Feature + In-article Images · Internal Links · SEO + AEO + GEO Ready</div>

    <form class="run-box" method="POST" action="/generate">
      <select name="site_name" style="width:180px;">
        <option value="solarcarehub.in">solarcarehub.in</option>
      </select>
      <input type="text" name="topic" style="flex:1;min-width:220px;" placeholder="Enter topic (ya khaali chhodein auto-search ke liye)" />
      <button type="submit" class="btn">+ Generate Draft</button>
    </form>

    {% for a in articles %}
    <div class="card">
      {% if a.feature_image %}
        <img class="thumb" src="{{ a.feature_image }}" alt="Featured" />
      {% endif %}
      <div class="card-body">
        <div class="card-title">
          {{ a.title }}
          <span class="pill {{ 'published' if a.status == 'published' else '' }}">• {{ a.status }}</span>
        </div>
        <div class="excerpt">{{ a.excerpt }}</div>
        <div class="meta">
          {{ a.site_name }} · <b>{{ a.word_count }} words</b> · fact-check {{ a.fact_check_score }} · {{ a.issues_count }} issue(s)
          {% if a.focus_keyword %} · kw: <b>{{ a.focus_keyword }}</b>{% endif %}
          {% if a.indexing_status and a.indexing_status != 'pending' %} · Indexing: <b>{{ a.indexing_status }}</b>{% endif %}
        </div>
        <button class="btn" onclick='openModal({{ a|tojson }})'>Open &amp; review</button>
        {% if a.published_url %}
          <a class="btn btn-green" href="{{ a.published_url }}" target="_blank" style="margin-left:8px;">View Live Post</a>
        {% endif %}
      </div>
    </div>
    {% else %}
    <div class="card"><div class="card-body">No drafts yet. Upar topic daalein ya sidebar mein <b>+ Auto Find Topic</b> par click karein!</div></div>
    {% endfor %}
  </div>

  <div id="editModal" class="modal">
    <div class="modal-content">
      <h2>Review &amp; Publish to solarcarehub.in</h2>
      <form method="POST" action="/publish">
        <input type="hidden" name="id" id="m_id" />
        <label>Title</label>
        <input type="text" name="title" id="m_title" />
        <label>Feature Image URL</label>
        <input type="text" name="feature_image" id="m_feat_img" />
        <label>Meta Title (SEO)</label>
        <input type="text" name="meta_title" id="m_meta_title" />
        <label>Meta Description (SEO)</label>
        <input type="text" name="meta_desc" id="m_meta_desc" />
        <label>URL Slug</label>
        <input type="text" name="slug" id="m_slug" />
        <label>Content HTML (1200+ words, Images, Internal Links, FAQ)</label>
        <textarea name="content_html" id="m_html" rows="12"></textarea>
        <div style="margin-top:16px;display:flex;gap:10px;justify-content:flex-end;">
          <button type="button" class="btn btn-red" onclick="closeModal()">Close</button>
          <button type="submit" class="btn btn-green">Approve &amp; Publish Live</button>
        </div>
      </form>
    </div>
  </div>

  <script>
    function openModal(a) {
      document.getElementById('m_id').value = a.id;
      document.getElementById('m_title').value = a.title || '';
      document.getElementById('m_feat_img').value = a.feature_image || '';
      document.getElementById('m_meta_title').value = a.meta_title || '';
      document.getElementById('m_meta_desc').value = a.meta_description || '';
      document.getElementById('m_slug').value = a.slug || '';
      document.getElementById('m_html').value = a.content_html || '';
      document.getElementById('editModal').style.display = 'flex';
    }
    function closeModal() {
      document.getElementById('editModal').style.display = 'none';
    }
  </script>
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
            cur.execute("SELECT * FROM articles ORDER BY id DESC LIMIT 30;")
            articles = cur.fetchall()
            cur.close()
            conn.close()
        except Exception as e:
            return f"<h3>Database Error:</h3><pre>{e}</pre>", 500
    review_count = sum(1 for a in articles if a["status"] == "review")
    return render_template_string(DASHBOARD_HTML, articles=articles, review_count=review_count)

@app.route("/generate", methods=["POST"])
def generate():
    try:
        site_name = request.form.get("site_name", "solarcarehub.in")
        topic = request.form.get("topic", "").strip()
        if not topic:
            topic = fetch_latest_topic("solar panel cleaning maintenance India")
        generate_article(site_name, topic)
        return '<script>window.location.href="/";</script>'
    except Exception as e:
        return f"<h3>Generate Error:</h3><pre>{e}</pre><br><a href='/'>← Back</a>", 500

@app.route("/auto-find")
def auto_find():
    try:
        site_name = request.args.get("site", "solarcarehub.in")
        niche = request.args.get("niche", "solar panel cleaning India")
        topic = fetch_latest_topic(niche)
        generate_article(site_name, topic)
        return '<script>window.location.href="/";</script>'
    except Exception as e:
        return f"<h3>Auto Find Error:</h3><pre>{e}</pre><br><a href='/'>← Back</a>", 500

@app.route("/api/cron-run")
def cron_run():
    if request.args.get("key") != CRON_SECRET:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        topic = fetch_latest_topic("solar panel maintenance India")
        generate_article("solarcarehub.in", topic)
        return jsonify({"status": "draft_created", "topic": topic})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/publish", methods=["POST"])
def publish():
    article_id = request.form.get("id")
    title = request.form.get("title")
    feature_image = request.form.get("feature_image")
    meta_title = request.form.get("meta_title")
    meta_desc = request.form.get("meta_desc")
    slug = request.form.get("slug")
    content_html = request.form.get("content_html")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT schema_json FROM articles WHERE id=%s", (article_id,))
    row = cur.fetchone()
    schema_json = row["schema_json"] if row else ""

    payload = {
        "secret": WEBHOOK_SECRET,
        "title": title,
        "feature_image": feature_image,
        "meta_title": meta_title,
        "meta_description": meta_desc,
        "slug": slug,
        "content_html": content_html,
        "schema_json": schema_json
    }
    published_url = ""
    indexing_status = "webhook_failed"
    try:
        r = requests.post(WEBHOOK_URL, json=payload, timeout=20)
        res = r.json()
        if res.get("status") == "success":
            published_url = res.get("published_url", "")
            indexing_status = ping_indexnow(published_url)
    except Exception as e:
        indexing_status = f"error: {str(e)}"

    cur.execute("""
        UPDATE articles
        SET title=%s, feature_image=%s, meta_title=%s, meta_description=%s, slug=%s, content_html=%s,
            published_url=%s, indexing_status=%s, status='published'
        WHERE id=%s
    """, (title, feature_image, meta_title, meta_desc, slug, content_html, published_url, indexing_status, article_id))
    conn.commit()
    cur.close()
    conn.close()
    return '<script>window.location.href="/";</script>'

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
