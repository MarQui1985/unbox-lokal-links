"""Meta Graph API publisher for Unbox Lokal (Facebook Reels + first comment, Instagram Reels)."""

import os
import time
from pathlib import Path
from typing import Dict, Optional
import requests

from config import META_ACCESS_TOKEN, META_FB_PAGE_ID, META_IG_USER_ID

GRAPH_BASE = "https://graph.facebook.com/v21.0"


def is_meta_configured() -> bool:
    return bool(META_ACCESS_TOKEN and (META_FB_PAGE_ID or META_IG_USER_ID))


def publish_facebook_reel(
    video_path: Path,
    caption: str,
    first_comment: Optional[str] = None,
) -> Dict[str, str]:
    """Upload a Reel to the Unbox Lokal Facebook Page and optionally post the first comment."""
    if not (META_ACCESS_TOKEN and META_FB_PAGE_ID):
        return {"status": "skipped", "reason": "META_FB_PAGE_ID or META_ACCESS_TOKEN not set."}

    # Step 1: Initialize upload session
    init_resp = requests.post(
        f"{GRAPH_BASE}/{META_FB_PAGE_ID}/video_reels",
        data={"upload_phase": "start", "access_token": META_ACCESS_TOKEN},
        timeout=30,
    )
    init_resp.raise_for_status()
    init_data = init_resp.json()
    video_id = init_data["video_id"]
    upload_url = init_data["upload_url"]

    # Step 2: Upload binary video via rupload
    file_size = os.path.getsize(video_path)
    with open(video_path, "rb") as f:
        up_resp = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {META_ACCESS_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=f,
            timeout=180,
        )
    up_resp.raise_for_status()

    # Step 3: Finish & publish Reel
    fin_resp = requests.post(
        f"{GRAPH_BASE}/{META_FB_PAGE_ID}/video_reels",
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": caption,
            "access_token": META_ACCESS_TOKEN,
        },
        timeout=60,
    )
    fin_resp.raise_for_status()

    comment_id = ""
    if first_comment:
        time.sleep(3)
        c_resp = requests.post(
            f"{GRAPH_BASE}/{video_id}/comments",
            data={"message": first_comment, "access_token": META_ACCESS_TOKEN},
            timeout=30,
        )
        if c_resp.ok:
            comment_id = c_resp.json().get("id", "")

    return {"status": "published", "video_id": video_id, "comment_id": comment_id}


def publish_instagram_reel(video_path: Path, caption: str) -> Dict[str, str]:
    """Upload a Reel to @unboxlokal using Meta Graph API resumable upload."""
    if not (META_ACCESS_TOKEN and META_IG_USER_ID):
        return {"status": "skipped", "reason": "META_IG_USER_ID or META_ACCESS_TOKEN not set."}

    # Step 1: Create media container with resumable upload
    c_resp = requests.post(
        f"{GRAPH_BASE}/{META_IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "access_token": META_ACCESS_TOKEN,
        },
        timeout=30,
    )
    c_resp.raise_for_status()
    c_data = c_resp.json()
    container_id = c_data["id"]
    upload_uri = c_data["uri"]

    # Step 2: Upload video bytes
    file_size = os.path.getsize(video_path)
    with open(video_path, "rb") as f:
        u_resp = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {META_ACCESS_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=f,
            timeout=180,
        )
    u_resp.raise_for_status()

    # Step 3: Poll container status until FINISHED
    for _ in range(20):
        time.sleep(4)
        st = requests.get(
            f"{GRAPH_BASE}/{container_id}",
            params={"fields": "status_code", "access_token": META_ACCESS_TOKEN},
            timeout=20,
        ).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            return {"status": "error", "reason": str(st)}

    # Step 4: Publish
    p_resp = requests.post(
        f"{GRAPH_BASE}/{META_IG_USER_ID}/media_publish",
        data={"creation_id": container_id, "access_token": META_ACCESS_TOKEN},
        timeout=60,
    )
    p_resp.raise_for_status()
    return {"status": "published", "media_id": p_resp.json().get("id", "")}
