"""Standalone Telegram Bot for Unbox Lokal Mode B Affiliate Automation."""

import asyncio
import html
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from bio_updater import update_bio_page
from config import ALLOWED_TELEGRAM_USER_ID, JOBS_DIR, TELEGRAM_BOT_TOKEN, WORKSPACE_DIR
from publisher import is_meta_configured, publish_facebook_reel, publish_instagram_reel
from script_gen import append_hook_history, generate_content_package
from video_pipeline import render_mode_b_reel

# In-memory store for pending approval jobs, photo batches, and draft links
PENDING_JOBS: Dict[str, Dict[str, Any]] = {}
DRAFT_PHOTOS: Dict[int, List[Path]] = {}
DRAFT_LINKS: Dict[int, str] = {}
DRAFT_META: Dict[int, Dict[str, str]] = {}


def _is_authorized(user_id: int) -> bool:
    if not ALLOWED_TELEGRAM_USER_ID:
        return True
    return str(user_id) == str(ALLOWED_TELEGRAM_USER_ID)


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_")
    return clean[:40] or "Unbox_Find"


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    if not _is_authorized(update.effective_user.id):
        await update.message.reply_text("Unauthorized user.")
        return

    msg = (
        "👋 *Unbox Lokal Affiliate Bot (Mode B - Free)*\n\n"
        "Mga pwede mong gawin:\n"
        "1️⃣ Mag-send ng *1–5 product photos* dito sa chat, tapos mag-send ng product details gamit ang format:\n"
        "`render: Product Name | ₱399 | 4.9 | 5K+ sold | Key specs | https://s.shopee.ph/xxxx`\n\n"
        "2️⃣ O mag-chat ng: `find product about [niche]` para sa quick guide & setup.\n"
        "3️⃣ I-type ang `/myid` para makuha ang Telegram User ID mo.\n\n"
        "⚠️ Walang ipo-post hangga't hindi mo pinipindot ang *Approve & Post*!"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message:
        return
    await update.message.reply_text(f"Your Telegram User ID: `{update.effective_user.id}`", parse_mode="Markdown")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.message.photo:
        return
    uid = update.effective_user.id
    if not _is_authorized(uid):
        return

    photo = update.message.photo[-1]
    tg_file = await context.bot.get_file(photo.file_id)

    batch_dir = JOBS_DIR / f"draft_{uid}"
    batch_dir.mkdir(parents=True, exist_ok=True)
    idx = len(DRAFT_PHOTOS.get(uid, [])) + 1
    out_path = batch_dir / f"img_{idx:02d}.jpg"
    await tg_file.download_to_drive(custom_path=str(out_path))

    DRAFT_PHOTOS.setdefault(uid, []).append(out_path)
    count = len(DRAFT_PHOTOS[uid])

    # If user also included a caption starting with render:, trigger immediately
    caption = (update.message.caption or "").strip()
    if caption.lower().startswith("render:"):
        await _run_render_job(update, context, caption[7:].strip(), DRAFT_PHOTOS.pop(uid, []))
        return

    await update.message.reply_text(
        f"📸 Saved photo #{count}. Mag-send pa ng photos o i-reply na ang:\n"
        "`render: Product Name | ₱399 | 4.9 | 5K+ sold | Key specs | https://s.shopee.ph/xxxx`",
        parse_mode="Markdown",
    )


def _extract_shopee_share_info(text: str) -> Tuple[str, str, str]:
    """Extract URL, candidate title, and candidate price from a Shopee link or Share text."""
    url_match = re.search(r"https?://[^\s]+", text)
    url = url_match.group(0).rstrip(").,!?") if url_match else ""

    price_match = re.search(r"(?:₱|PHP\s?)\s?[\d,]+(?:\.\d{1,2})?", text, re.IGNORECASE)
    price = price_match.group(0).replace(" ", "") if price_match else ""

    cleaned = text
    if url:
        cleaned = cleaned.replace(url, "")
    cleaned = re.sub(r"(?i)^check out\s+", "", cleaned.strip())
    cleaned = re.sub(r"(?i)\s+for\s+(?:₱|PHP\s?)[\d,]+(?:\.\d{1,2})?!?", "", cleaned)
    cleaned = re.sub(r"(?i)get it on shopee now!?", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|!.")
    return url, cleaned, price


def _fetch_public_og_metadata(url: str, draft_dir: Path, next_idx: int) -> Dict[str, Any]:
    """
    Attempt a single polite public GET to read OpenGraph tags (no anti-bot/CAPTCHA bypass).
    Returns extracted title, price, and optional downloaded image path.
    """
    result: Dict[str, Any] = {"ok": False, "title": "", "price": "", "image_path": None, "reason": ""}
    try:
        resp = requests.get(
            url,
            allow_redirects=True,
            timeout=12,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        final_url = resp.url.lower()
        if resp.status_code != 200 or any(k in final_url for k in ("login", "verify", "captcha")):
            result["reason"] = f"Blocked or gated by Shopee (HTTP {resp.status_code})."
            return result

        body = resp.text
        og_title = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', body, re.I)
        og_img = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', body, re.I)
        og_desc = re.search(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']', body, re.I)

        title = html.unescape(og_title.group(1)).strip() if og_title else ""
        if any(bad in title.lower() for bad in ("login", "shopee philippines | buy and sell", "captcha")):
            title = ""

        desc = html.unescape(og_desc.group(1)).strip() if og_desc else ""
        price_match = re.search(r"(?:₱|PHP\s?)\s?[\d,]+(?:\.\d{1,2})?", f"{title} {desc}", re.I)
        price = price_match.group(0).replace(" ", "") if price_match else ""

        image_path: Optional[Path] = None
        if og_img:
            img_url = html.unescape(og_img.group(1)).strip()
            img_resp = requests.get(img_url, timeout=12)
            if img_resp.ok and img_resp.content and "image" in img_resp.headers.get("Content-Type", ""):
                draft_dir.mkdir(parents=True, exist_ok=True)
                out_path = draft_dir / f"img_{next_idx:02d}.jpg"
                out_path.write_bytes(img_resp.content)
                image_path = out_path

        if not title and not image_path:
            result["reason"] = "Shopee did not expose public product metadata."
            return result

        result.update({"ok": True, "title": title, "price": price, "image_path": image_path})
        return result
    except Exception as exc:
        result["reason"] = str(exc)
        return result


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.message or not update.message.text:
        return
    uid = update.effective_user.id
    if not _is_authorized(uid):
        return

    text = update.message.text.strip()
    lower = text.lower()

    if lower.startswith("render:") or "|" in text:
        raw_spec = text[7:].strip() if lower.startswith("render:") else text
        images = DRAFT_PHOTOS.pop(uid, [])
        if not images:
            await update.message.reply_text(
                "❗ Mag-send muna ng 1–5 product photos dito bago mag-`render:`.",
                parse_mode="Markdown",
            )
            return
        await _run_render_job(update, context, raw_spec, images, fallback_link=DRAFT_LINKS.pop(uid, ""))
        DRAFT_META.pop(uid, None)
        return

    if "shopee.ph" in lower or re.search(r"https?://", lower):
        url, share_title, share_price = _extract_shopee_share_info(text)
        if url:
            DRAFT_LINKS[uid] = url
        draft_dir = JOBS_DIR / f"draft_{uid}"
        next_idx = len(DRAFT_PHOTOS.get(uid, [])) + 1

        wait_msg = await update.message.reply_text("🔎 Chine-check ang public info ng link...")
        og = await asyncio.to_thread(_fetch_public_og_metadata, url, draft_dir, next_idx)

        if og.get("image_path"):
            DRAFT_PHOTOS.setdefault(uid, []).append(og["image_path"])

        title = og.get("title") or share_title
        price = og.get("price") or share_price
        if title or price:
            DRAFT_META[uid] = {"title": title, "price": price}

        photo_count = len(DRAFT_PHOTOS.get(uid, []))
        if og.get("ok") and photo_count > 0 and title and price:
            await wait_msg.edit_text(f"✅ Nakuha ang info para sa *{title}* ({price})! Nagre-render na...", parse_mode="Markdown")
            images = DRAFT_PHOTOS.pop(uid, [])
            link = DRAFT_LINKS.pop(uid, url)
            DRAFT_META.pop(uid, None)
            await _run_render_job(update, context, f"{title} | {price} | 4.9 | Verified find | | {link}", images)
            return

        notes = [f"🔗 Link saved: `{url}`"]
        if title:
            notes.append(f"🏷️ Title: *{title}*")
        if price:
            notes.append(f"💰 Price: *{price}*")
        if photo_count:
            notes.append(f"📸 Photos saved: *{photo_count}*")
        else:
            notes.append("⚠️ Na-block ng Shopee ang auto-fetch ng photos/details.")

        await wait_msg.edit_text(
            "\n".join(notes)
            + "\n\nMag-send na lang ng **1–5 product photos** tapos i-reply ang:\n"
            + "`Product Name | ₱Presyo | Short Specs`",
            parse_mode="Markdown",
        )
        return

    if "find product" in lower or "hanap" in lower:
        await update.message.reply_text(
            "🔍 *Product Discovery Mode*\n\n"
            "Para sigurado ang real-time Shopee price, rating, at `s.shopee.ph` affiliate link mo:\n"
            "1. Pumili ng top item sa Shopee Affiliate Portal (4.8★+, high sold, mataas commission).\n"
            "2. I-save o i-forward dito ang 2–5 product photos.\n"
            "3. I-send ito:\n"
            "`render: Product Name | ₱Presyo | 4.9 | 5K+ sold | Short Specs | https://s.shopee.ph/xxxx`\n\n"
            "Pagka-send mo, automatic ko nang gagawin ang Taglish voiceover, subtitles, video, at captions!",
            parse_mode="Markdown",
        )
        return

    await update.message.reply_text(
        "Hindi ko nakuha yung command. I-type ang `/start` para makita ang format."
    )


async def _run_render_job(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    raw_spec: str,
    images: List[Path],
    fallback_link: str = "",
) -> None:
    parts = [p.strip() for p in raw_spec.split("|")]
    title = parts[0] if len(parts) > 0 and parts[0] else "Viral Budol Find"
    price = parts[1] if len(parts) > 1 and parts[1] else "₱399"
    rating = parts[2] if len(parts) > 2 and parts[2] else "4.9"
    sold = parts[3] if len(parts) > 3 and parts[3] else "5K+ sold"
    specs = parts[4] if len(parts) > 4 and parts[4] else "compact, matibay, at sulit"
    fb_link = parts[5] if len(parts) > 5 and parts[5] else fallback_link

    slug = _slugify(title)
    job_id = f"{slug}_{int(time.time())}"
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    status_msg = await update.message.reply_text(
        f"⏳ Ginagawa na ang Mode B video para sa *{title}*...\n"
        "(Script -> Taglish Voiceover -> Whisper Subtitles -> 1080×1920 Render)",
        parse_mode="Markdown",
    )

    product = {
        "title": title,
        "price": price,
        "rating": rating,
        "sold": sold,
        "specs": specs,
        "fb_link": fb_link,
    }

    pkg = await asyncio.to_thread(generate_content_package, product)
    final_mp4 = await asyncio.to_thread(
        render_mode_b_reel,
        job_dir,
        slug,
        pkg["voiceover_script"],
        images,
        pkg.get("hud_badges", []),
    )

    PENDING_JOBS[job_id] = {
        "product": product,
        "package": pkg,
        "video_path": final_mp4,
    }

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Approve & Post", callback_data=f"approve:{job_id}"),
            InlineKeyboardButton("❌ Cancel", callback_data=f"cancel:{job_id}"),
        ]
    ])

    await status_msg.edit_text("✅ Tapos na ang video! Ipinapadala na sa'yo para ma-review...")

    with open(final_mp4, "rb") as vf:
        await update.message.reply_video(
            video=vf,
            caption=f"🎬 *{title}* ({price})\nPanoorin muna bago i-post sa Unbox Lokal.",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )

    captions_preview = (
        f"📘 *FB Caption:*\n{pkg['fb_caption']}\n\n"
        f"💬 *FB First Comment:*\n{pkg.get('fb_first_comment', '(no link provided)')}\n\n"
        f"📸 *IG Caption:*\n{pkg['ig_caption']}\n\n"
        f"🎵 *TikTok Caption (Zero Shopee):*\n{pkg['tiktok_caption']}"
    )
    await update.message.reply_text(captions_preview, parse_mode="Markdown")


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()

    action, job_id = query.data.split(":", 1)
    job = PENDING_JOBS.get(job_id)
    if not job:
        await query.edit_message_caption(caption="⚠️ Expired or already processed.")
        return

    if action == "cancel":
        PENDING_JOBS.pop(job_id, None)
        await query.edit_message_caption(caption="❌ Cancelled. Walang na-post.")
        return

    if action == "approve":
        pkg = job["package"]
        product = job["product"]
        video_path: Path = job["video_path"]

        append_hook_history(
            find_number=int(time.time()),
            product=product["title"],
            archetype=pkg["archetype"],
            opening_line=pkg["opening_line"],
        )
        bio_status = await asyncio.to_thread(
            update_bio_page,
            product["title"],
            product.get("price", ""),
            product.get("fb_link", ""),
        )

        if not is_meta_configured():
            PENDING_JOBS.pop(job_id, None)
            await query.edit_message_caption(
                caption=(
                    f"✅ Approved! Saved to hook_history.json & bio page ({bio_status}).\n"
                    "ℹ️ Wala pang Meta Graph API keys sa `.env`, kaya pwede mo nang i-save at i-post "
                    "gamit ang captions sa baba."
                )
            )
            return

        await query.edit_message_caption(caption="🚀 Approved! Nagpo-post na sa Unbox Lokal (FB & IG)...")
        fb_res = await asyncio.to_thread(
            publish_facebook_reel,
            video_path,
            pkg["fb_caption"],
            pkg.get("fb_first_comment") or None,
        )
        ig_res = await asyncio.to_thread(
            publish_instagram_reel,
            video_path,
            pkg["ig_caption"],
        )
        PENDING_JOBS.pop(job_id, None)
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=(
                f"🎉 *Publish Result:*\n"
                f"• Facebook Reels: `{fb_res}`\n"
                f"• Instagram Reels: `{ig_res}`\n"
                f"• Bio Link Page: `{bio_status}`\n"
                f"• TikTok: Gamitin ang video + TikTok-safe caption sa itaas."
            ),
            parse_mode="Markdown",
        )


def main() -> None:
    if not TELEGRAM_BOT_TOKEN:
        raise SystemExit("ERROR: Set TELEGRAM_BOT_TOKEN in affiliate_bot/.env first.")

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("myid", cmd_myid))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))

    print("Unbox Lokal Telegram Bot is running... Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
