"""Auto-updating Link-in-Bio page generator (and optional Git auto-push) for Unbox Lokal."""

import html
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from config import WORKSPACE_DIR

BIO_DIR = WORKSPACE_DIR / "bio"
LINKS_JSON = BIO_DIR / "links.json"
INDEX_HTML = BIO_DIR / "index.html"


def load_bio_links() -> List[Dict[str, Any]]:
    if not LINKS_JSON.exists():
        return []
    try:
        data = json.loads(LINKS_JSON.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def render_bio_html(links: List[Dict[str, Any]]) -> str:
    cards_html = []
    for idx, item in enumerate(links):
        title = html.escape(str(item.get("title", "Trending Find")))
        price = html.escape(str(item.get("price", "")))
        url = html.escape(str(item.get("url", "#")))
        added = html.escape(str(item.get("added_at", "")))
        badge = '<span class="badge-new">NEW FIND</span>' if idx == 0 else ""
        price_pill = f'<span class="price">{price}</span>' if price else ""
        cards_html.append(
            f"""
        <a class="card" href="{url}" target="_blank" rel="noopener noreferrer">
          <div class="card-top">
            {badge}
            {price_pill}
          </div>
          <div class="card-title">{title}</div>
          <div class="card-cta">Check Deal &amp; Buy Here →</div>
          <div class="card-date">{added}</div>
        </a>"""
        )

    if not cards_html:
        cards_html.append(
            '<div class="empty">Wala pang na-approve na finds. Abangan ang next budol!</div>'
        )

    cards_block = "\n".join(cards_html)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Unbox Lokal | Tech &amp; Smart Finds PH</title>
  <style>
    :root {{
      --bg: #0b0d12;
      --card: #151923;
      --card-hover: #1c2230;
      --border: #262d3d;
      --text: #f3f5f8;
      --muted: #9aa4b2;
      --accent: #ff6b2b;
      --accent-soft: rgba(255, 107, 43, 0.16);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at top, #182032 0%, var(--bg) 55%);
      color: var(--text);
      min-height: 100vh;
      padding: 28px 16px 48px;
    }}
    .wrap {{ max-width: 520px; margin: 0 auto; }}
    .header {{ text-align: center; margin-bottom: 22px; }}
    .avatar {{
      width: 72px; height: 72px; border-radius: 50%;
      margin: 0 auto 12px;
      background: linear-gradient(135deg, #ff6b2b, #ff9f43);
      display: grid; place-items: center;
      font-weight: 800; font-size: 24px; color: #fff;
      box-shadow: 0 8px 24px rgba(255, 107, 43, 0.35);
    }}
    h1 {{ margin: 0; font-size: 22px; letter-spacing: -0.3px; }}
    .sub {{ margin: 6px 0 0; color: var(--muted); font-size: 14px; }}
    .search {{
      width: 100%; padding: 12px 14px; margin: 18px 0 16px;
      border-radius: 12px; border: 1px solid var(--border);
      background: var(--card); color: var(--text); font-size: 14px;
      outline: none;
    }}
    .search:focus {{ border-color: var(--accent); }}
    .list {{ display: flex; flex-direction: column; gap: 12px; }}
    .card {{
      display: block; text-decoration: none; color: inherit;
      background: var(--card); border: 1px solid var(--border);
      border-radius: 16px; padding: 16px;
      transition: transform 0.15s ease, background 0.15s ease, border-color 0.15s ease;
    }}
    .card:hover {{ transform: translateY(-2px); background: var(--card-hover); border-color: var(--accent); }}
    .card-top {{ display: flex; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }}
    .badge-new {{
      background: var(--accent); color: #fff; font-size: 11px;
      font-weight: 700; padding: 3px 8px; border-radius: 999px;
    }}
    .price {{
      background: var(--accent-soft); color: #ff9a6c; font-size: 12px;
      font-weight: 700; padding: 3px 9px; border-radius: 999px;
    }}
    .card-title {{ font-size: 16px; font-weight: 700; line-height: 1.35; }}
    .card-cta {{ margin-top: 8px; font-size: 13px; font-weight: 600; color: #ff8c5a; }}
    .card-date {{ margin-top: 4px; font-size: 11px; color: var(--muted); }}
    .empty {{ text-align: center; color: var(--muted); padding: 24px; background: var(--card); border-radius: 14px; }}
    .footer {{ text-align: center; margin-top: 28px; font-size: 12px; color: var(--muted); }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <div class="avatar">UL</div>
      <h1>Unbox Lokal</h1>
      <p class="sub">Tech &amp; Smart Finds PH • Verified Budol Links</p>
    </div>
    <input id="q" class="search" type="search" placeholder="Search find (e.g. fan, powerbank, charger)..." />
    <div id="list" class="list">
{cards_block}
    </div>
    <div class="footer">Affiliate links may earn a small commission at no extra cost to you.</div>
  </div>
  <script>
    const q = document.getElementById('q');
    const cards = Array.from(document.querySelectorAll('.card'));
    q.addEventListener('input', () => {{
      const term = q.value.trim().toLowerCase();
      cards.forEach(c => {{
        c.style.display = c.innerText.toLowerCase().includes(term) ? 'block' : 'none';
      }});
    }});
  </script>
</body>
</html>
"""


def _try_git_push(title: str) -> str:
    """Push bio/ changes if WORKSPACE_DIR is a git repo with an origin remote."""
    try:
        chk = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(WORKSPACE_DIR),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if chk.returncode != 0:
            return "local-only (no git repo yet)"

        rem = subprocess.run(
            ["git", "remote"],
            cwd=str(WORKSPACE_DIR),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if not rem.stdout.strip():
            return "local-only (no git remote)"

        subprocess.run(["git", "add", "bio/"], cwd=str(WORKSPACE_DIR), check=True, timeout=15)
        subprocess.run(
            ["git", "commit", "-m", f"Update bio link: {title[:40]}"],
            cwd=str(WORKSPACE_DIR),
            capture_output=True,
            text=True,
            timeout=15,
        )
        push = subprocess.run(
            ["git", "push"],
            cwd=str(WORKSPACE_DIR),
            capture_output=True,
            text=True,
            timeout=30,
        )
        return "pushed live" if push.returncode == 0 else f"push failed: {push.stderr.strip()[:120]}"
    except Exception as exc:
        return f"local-only ({exc})"


def update_bio_page(title: str, price: str, url: str) -> str:
    """Prepend a newly approved product link to bio/links.json and regenerate bio/index.html."""
    BIO_DIR.mkdir(parents=True, exist_ok=True)
    links = load_bio_links()
    if url:
        links = [item for item in links if item.get("url") != url]
        links.insert(
            0,
            {
                "title": title,
                "price": price,
                "url": url,
                "added_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            },
        )
    LINKS_JSON.write_text(json.dumps(links, indent=2, ensure_ascii=False), encoding="utf-8")
    INDEX_HTML.write_text(render_bio_html(links), encoding="utf-8")
    return _try_git_push(title) if url else "updated (no product URL)"
