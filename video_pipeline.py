"""Mode B (0-credit) 1080x1920 video pipeline: edge-tts + Whisper subtitles + FFmpeg."""

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple
import edge_tts
from faster_whisper import WhisperModel

from config import EDGE_TTS_VOICE, VIDEO_FPS, VIDEO_HEIGHT, VIDEO_WIDTH

ENCODER = "libopenh264"


async def _synthesize_tts(text: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text, EDGE_TTS_VOICE, rate="+4%")
    await communicate.save(str(out_mp3))


def get_media_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return float(out)


def _format_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def build_whisper_ass(audio_path: Path, ass_path: Path) -> None:
    """Transcribe voiceover with faster-whisper and generate safe-zone ASS subtitles."""
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(audio_path), word_timestamps=True)

    words: List[Tuple[str, float, float]] = []
    for seg in segments:
        if seg.words:
            for w in seg.words:
                txt = w.word.strip()
                if txt:
                    words.append((txt, w.start, w.end))

    # Group into 3-4 word punchy phrase cards
    cards: List[Tuple[str, float, float]] = []
    chunk: List[Tuple[str, float, float]] = []
    for w in words:
        chunk.append(w)
        if len(chunk) >= 4 or w[0].endswith((".", "!", "?", ",")):
            phrase = " ".join(x[0] for x in chunk)
            cards.append((phrase, chunk[0][1], chunk[-1][2]))
            chunk = []
    if chunk:
        cards.append((" ".join(x[0] for x in chunk), chunk[0][1], chunk[-1][2]))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {VIDEO_WIDTH}\n"
        f"PlayResY: {VIDEO_HEIGHT}\n"
        "WrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,58,&H00FFFFFF,&H0000E5FF,&H00000000,&H99000000,"
        "-1,0,0,0,100,100,0,0,1,4,2,2,80,195,590,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    lines = [header]
    for phrase, start, end in cards:
        s_str = _format_ass_time(start)
        e_str = _format_ass_time(max(end, start + 0.25))
        safe_phrase = phrase.replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{s_str},{e_str},Default,,0,0,0,,{{\\fad(60,40)}}{safe_phrase.upper()}\n")

    ass_path.write_text("".join(lines), encoding="utf-8")


def render_mode_b_reel(
    job_dir: Path,
    slug: str,
    voiceover_script: str,
    image_paths: List[Path],
    hud_badges: List[str],
) -> Path:
    """
    End-to-end Mode B render:
    1. Synthesize Taglish voiceover via edge-tts
    2. Generate word-synced ASS subtitles via faster-whisper
    3. Animate images with 1080x1920 zoompan + blurred background
    4. Burn progress bar, HUD badges, ASS subtitles, -14 LUFS audio -> READY_TO_POST.mp4
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = job_dir / "tmp"
    tmp_dir.mkdir(exist_ok=True)

    vo_mp3 = job_dir / "voiceover.mp3"
    asyncio.run(_synthesize_tts(voiceover_script, vo_mp3))
    vo_dur = get_media_duration(vo_mp3)

    ass_path = job_dir / "subtitles.ass"
    build_whisper_ass(vo_mp3, ass_path)

    # Distribute total duration across available images
    if not image_paths:
        raise ValueError("At least 1 product image is required for Mode B rendering.")
    n_imgs = len(image_paths)
    seg_dur = max(2.2, (vo_dur + 0.4) / n_imgs)

    clip_paths: List[Path] = []
    for idx, img in enumerate(image_paths):
        out_clip = tmp_dir / f"seg_{idx:02d}.mp4"
        clip_paths.append(out_clip)
        frames = max(1, int(round(seg_dur * VIDEO_FPS)))
        z_expr = (
            f"1.0+0.08*on/{max(frames - 1, 1)}"
            if idx % 2 == 0
            else f"1.08-0.08*on/{max(frames - 1, 1)}"
        )
        fg = (
            f"[0:v]scale=4320:4320:flags=lanczos,"
            f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s=1080x1080:fps={VIDEO_FPS}[fg]"
        )
        bg = (
            f"[0:v]scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},gblur=sigma=30,"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=black@0.25:t=fill[bg]"
        )
        comp = "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]"

        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(img),
                "-filter_complex", f"{fg};{bg};{comp}",
                "-map", "[v]", "-t", f"{seg_dur:.2f}",
                "-c:v", ENCODER, "-b:v", "6M", "-pix_fmt", "yuv420p", "-r", str(VIDEO_FPS),
                str(out_clip),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    concat_txt = tmp_dir / "concat.txt"
    with open(concat_txt, "w", encoding="utf-8") as f:
        for p in clip_paths:
            f.write(f"file '{p.resolve().as_posix()}'\n")

    clean_video = tmp_dir / "clean_video.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(clean_video)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    total_dur = seg_dur * n_imgs
    badges = hud_badges if hud_badges else ["UNBOX LOKAL FIND", "CHECK COMMENT • LINK IN BIO"]
    badge_dur = total_dur / len(badges)
    badge_filters = []
    for i, label in enumerate(badges):
        t0 = i * badge_dur
        t1 = (i + 1) * badge_dur
        safe_label = label.replace(":", "\\:").replace("'", "\\'")
        badge_filters.append(
            f"drawtext=text='{safe_label}':fontcolor=white:fontsize=36:font=Arial:"
            f"box=1:boxcolor=black@0.68:boxborderw=18:"
            f"x=(w-text_w)/2:y=260:enable='between(t,{t0:.2f},{t1:.2f})'"
        )

    prog_bar = f"drawbox=x=0:y=0:w='iw*t/{total_dur:.2f}':h=10:color=0x00E5FF@0.9:t=fill"
    ass_escaped = ass_path.resolve().as_posix().replace(":", "\\:")
    vf_final = ",".join([prog_bar] + badge_filters + [f"ass='{ass_escaped}'"])

    final_mp4 = job_dir / f"{slug}_Reel_READY_TO_POST.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(clean_video), "-i", str(vo_mp3),
            "-filter_complex",
            f"[0:v]{vf_final}[v];"
            f"[1:a]loudnorm=I=-14:TP=-1.0:LRA=11,aformat=sample_rates=48000:channel_layouts=stereo[a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", ENCODER, "-b:v", "6M", "-pix_fmt", "yuv420p", "-r", str(VIDEO_FPS),
            "-c:a", "aac", "-b:a", "192k", "-shortest",
            str(final_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return final_mp4
