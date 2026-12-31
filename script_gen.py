"""Taglish script, hook rotation, and platform-safe caption generator for Unbox Lokal."""

import json
import re
import requests
from typing import Any, Dict, List
from config import GEMINI_API_KEY, HOOK_ARCHETYPES, HOOK_HISTORY_PATH


def load_hook_history() -> List[Dict[str, Any]]:
    """Load existing hook history entries from the workspace."""
    if not HOOK_HISTORY_PATH.exists():
        return []
    try:
        with open(HOOK_HISTORY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def pick_next_archetype() -> str:
    """Pick a hook archetype not used in the last 3 entries."""
    history = load_hook_history()
    recent = {entry.get("archetype") for entry in history[-3:]}
    for arch in HOOK_ARCHETYPES:
        if arch not in recent:
            return arch
    return HOOK_ARCHETYPES[0]


def append_hook_history(find_number: Any, product: str, archetype: str, opening_line: str) -> None:
    """Append a newly used hook to hook_history.json."""
    history = load_hook_history()
    history.append({
        "find_number": find_number,
        "product": product,
        "archetype": archetype,
        "opening_line": opening_line,
    })
    with open(HOOK_HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


def _strip_shopee_word(text: str) -> str:
    """Remove any accidental mention of Shopee for TikTok/master video safety."""
    return re.sub(r"\bshopee\b", "online", text, flags=re.IGNORECASE)


def generate_content_package(product: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generate Taglish voiceover script (20-25s), HUD badges, and FB/IG/TikTok captions.
    Uses Gemini API if GEMINI_API_KEY is configured; otherwise uses a clean Taglish template.
    """
    archetype = pick_next_archetype()
    title = product.get("title", "Trending Find")
    price = product.get("price", "₱399")
    orig_price = product.get("orig_price", "")
    rating = product.get("rating", "4.9")
    sold = product.get("sold", "5K+ sold")
    specs = product.get("specs", "compact, matibay, at sulit sa presyo")
    fb_link = product.get("fb_link", "")

    if GEMINI_API_KEY:
        prompt = f"""
You are a 35-year-old Filipino male tech & lifestyle creator for "Unbox Lokal".
Write a 20-25 second Taglish voiceover script (~48-55 words) and social media captions for this product:
- Title: {title}
- Price: {price} (Original: {orig_price})
- Rating/Sold: {rating} stars, {sold}
- Key Specs: {specs}
- Hook Archetype to use: {archetype}

STRICT RULES:
1. First spoken sentence MUST be <= 8 words, no brand name, scroll-stopping hook.
2. NEVER include the word "Shopee" anywhere in voiceover_script, hud_badges, or tiktok_caption.
3. End voiceover_script with a neutral CTA like "Check comment o link in bio!"
4. Return ONLY valid JSON with keys:
   "voiceover_script" (string),
   "opening_line" (string, first sentence),
   "hud_badges" (list of 4 short uppercase strings, max 32 chars each),
   "fb_caption" (string with hashtags),
   "ig_caption" (string pointing to Link in Bio + hashtags),
   "tiktok_caption" (string, zero Shopee mention + hashtags).
"""
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=30,
            )
            if resp.ok:
                raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                match = re.search(r"\{.*\}", raw_text, re.DOTALL)
                if match:
                    pkg = json.loads(match.group(0))
                    pkg["archetype"] = archetype
                    pkg["voiceover_script"] = _strip_shopee_word(pkg.get("voiceover_script", ""))
                    pkg["tiktok_caption"] = _strip_shopee_word(pkg.get("tiktok_caption", ""))
                    pkg["hud_badges"] = [_strip_shopee_word(b) for b in pkg.get("hud_badges", [])]
                    return pkg
        except Exception as e:
            print(f"[script_gen] Gemini API fallback triggered: {e}")

    # Clean Taglish fallback template
    opening_line = f"Sulit ba talaga itong viral find na 'to?"
    vo_script = (
        f"{opening_line} Kung naghahanap ka ng practical na gamit na {specs}, "
        f"solid 'tong {title}. May {rating} star rating na at {sold} na ang nakabili. "
        f"Naka-promo lang siya ngayon sa {price}! "
        f"Check comment o link in bio!"
    )
    hud_badges = [
        "VIRAL BUDOL FIND",
        f"ONLY {price} • PROMO",
        f"{rating}★ • {sold.upper()}",
        "CHECK COMMENT • LINK IN BIO",
    ]
    fb_caption = (
        f"Grabe ang sulit nito! 😍 {title} — {rating}★ ({sold}) at naka-promo sa {price}!\n\n"
        f"👇 Nandito sa comment ang legit link!\n"
        f"#UnboxLokal #BudolFinds #SulitFinds #ShopeeFindsPH #HomeFindsPH"
    )
    ig_caption = (
        f"Sulit find alert! ✨ {title} for only {price} ({rating}★ | {sold}).\n\n"
        f"🔗 Check Link in Bio para sa legit product link!\n"
        f"#UnboxLokal #BudolFinds #FindsPH #ReelsPH"
    )
    tiktok_caption = (
        f"Sulit ba talaga 'to? 👀 {title} — {rating}★ ({sold}) at {price} lang!\n\n"
        f"🔗 Link in bio para makita ang promo!\n"
        f"#UnboxLokal #BudolFinds #TikTokMadeMeBuyItPH #SulitFinds #FYP"
    )

    return {
        "archetype": archetype,
        "opening_line": opening_line,
        "voiceover_script": _strip_shopee_word(vo_script),
        "hud_badges": hud_badges,
        "fb_caption": fb_caption,
        "ig_caption": ig_caption,
        "tiktok_caption": _strip_shopee_word(tiktok_caption),
        "fb_first_comment": f"🔥 Grab the promo price ({price}) here:\n{fb_link}" if fb_link else "",
    }
