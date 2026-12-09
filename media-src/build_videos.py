"""Build voiced promo/tour videos, WebVTT captions, and 30fps scenario clips.

Reads high-DPI portal screenshots and element coordinates captured by
`media-src/capture_portal.mjs` in MEDIA_CACHE_DIR, synthesizes British English
neural voiceovers via `edge_tts` (`en-GB-SoniaNeural`), and composites smooth
30 fps H.264 + AAC MP4s (plus WebVTT captions and scenario GIFs) via `ffmpeg`.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFont

FPS = 30
W, H = 1280, 720
FRAME_X, FRAME_Y, FRAME_W, FRAME_H = 56, 56, 1168, 572
SCALE = FRAME_W / 1280.0  # 0.9125; visible portal height = 572 / 0.9125 = 626.85 logical px
VISIBLE_PORTAL_H = FRAME_H / SCALE

VOICE = "en-GB-SoniaNeural"

CACHE_DIR = Path(
    os.environ.get(
        "MEDIA_CACHE_DIR",
        str(Path(tempfile.gettempdir()) / "sproutshield-media-cache"),
    )
)
VIDEO_DIR = Path("website/video")
IMG_DIR = Path("website/docs/img")
AUDIO_DIR = CACHE_DIR / "audio"

FONT_REG_PATH = "C:/Windows/Fonts/segoeui.ttf"
FONT_BOLD_PATH = "C:/Windows/Fonts/segoeuib.ttf"

VIDEO_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD_PATH if bold else FONT_REG_PATH, size)


F_H1 = font(44, True)
F_H2 = font(30, True)
F_SUB = font(21, False)
F_PILL = font(15, True)
F_CALLOUT_TITLE = font(18, True)
F_CALLOUT_BODY = font(16, False)
F_SMALL = font(15, False)


def ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 3 * t * t - 2 * t * t * t


def wrap_text(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=fnt) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def make_gradient_bg() -> Image.Image:
    bg = Image.new("RGB", (W, H), (13, 53, 45))
    draw = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        r = int(13 + t * 8)
        g = int(53 + t * 28)
        b = int(45 + t * 22)
        draw.line([(0, y), (W, y)], fill=(r, g, b))
    return bg


BG_BASE = make_gradient_bg()


def draw_shield_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int = 26) -> None:
    s = size / 36.0
    pts = [
        (cx, cy - 16 * s),
        (cx + 13 * s, cy - 11 * s),
        (cx + 13 * s, cy - 1 * s),
        (cx, cy + 16 * s),
        (cx - 13 * s, cy - 1 * s),
        (cx - 13 * s, cy - 11 * s),
    ]
    draw.polygon(pts, fill=(188, 234, 164))
    draw.line([(cx, cy + 8 * s), (cx, cy - 4 * s)], fill=(13, 53, 45), width=max(2, int(2.2 * s)))
    draw.arc(
        [cx - 8 * s, cy - 6 * s, cx + 1 * s, cy + 4 * s],
        start=180,
        end=360,
        fill=(13, 53, 45),
        width=max(2, int(2 * s)),
    )


def draw_cursor(overlay: Image.Image, x: float, y: float, click_progress: float | None = None) -> None:
    draw = ImageDraw.Draw(overlay, "RGBA")
    if click_progress is not None and 0.0 <= click_progress <= 1.0:
        radius = 8 + click_progress * 24
        alpha = int(220 * (1.0 - click_progress))
        draw.ellipse(
            [x - radius, y - radius, x + radius, y + radius],
            outline=(188, 234, 164, alpha),
            width=3,
        )
    pts = [
        (x, y),
        (x, y + 22),
        (x + 5.5, y + 17),
        (x + 10, y + 26),
        (x + 13.5, y + 24.5),
        (x + 9, y + 15.5),
        (x + 16, y + 15.5),
    ]
    draw.polygon([(px + 1.5, py + 1.5) for px, py in pts], fill=(0, 0, 0, 95))
    draw.polygon(pts, fill=(255, 255, 255, 255), outline=(13, 53, 45, 255))


def render_title_card(
    title: str,
    subtitle: str,
    badge: str,
    footer: str = "sproutshield.org  ·  github.com/sproutshield/sproutshield",
) -> Image.Image:
    frame = BG_BASE.copy().convert("RGBA")
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay, "RGBA")

    # Subtle decorative glow (alpha-composited properly)
    odraw.ellipse([W - 420, H - 360, W + 160, H + 160], fill=(36, 110, 88, 70))
    odraw.ellipse([-160, -160, 320, 320], fill=(188, 234, 164, 24))

    # Badge pill background
    bw = odraw.textlength(badge, font=F_PILL) + 34
    bx = (W - bw) / 2
    odraw.rounded_rectangle([bx, 206, bx + bw, 238], radius=16, fill=(24, 78, 63, 210), outline=(188, 234, 164, 160), width=2)

    # Footer pill background
    fw = odraw.textlength(footer, font=F_CALLOUT_TITLE) + 40
    fx = (W - fw) / 2
    odraw.rounded_rectangle([fx, 590, fx + fw, 634], radius=22, fill=(8, 36, 29, 225), outline=(188, 234, 164, 110), width=2)

    frame = Image.alpha_composite(frame, overlay)
    draw = ImageDraw.Draw(frame, "RGBA")

    # Top brand mark
    draw_shield_icon(draw, W // 2 - 96, 152, size=42)
    draw.text((W // 2 - 64, 128), "SproutShield", font=font(34, True), fill=(242, 251, 246))

    # Badge text
    draw.text((bx + 17, 212), badge, font=F_PILL, fill=(188, 234, 164))

    # Headline
    lines = wrap_text(draw, title, F_H1, 1020)
    y = 268
    for ln in lines:
        lw = draw.textlength(ln, font=F_H1)
        draw.text(((W - lw) / 2, y), ln, font=F_H1, fill=(255, 255, 255))
        y += 56

    # Subtitle
    sub_lines = wrap_text(draw, subtitle, F_SUB, 880)
    y += 14
    for ln in sub_lines:
        lw = draw.textlength(ln, font=F_SUB)
        draw.text(((W - lw) / 2, y), ln, font=F_SUB, fill=(214, 236, 224))
        y += 32

    # Footer text
    draw.text((fx + 20, 601), footer, font=F_CALLOUT_TITLE, fill=(188, 234, 164))

    return frame.convert("RGB")


def render_scam_card_scene() -> Image.Image:
    """Split promo scene: incoming scam warning card + Scam Shield policy."""
    frame = BG_BASE.copy().convert("RGBA")
    draw = ImageDraw.Draw(frame, "RGBA")

    # Header
    draw_shield_icon(draw, 74, 30, size=24)
    draw.rounded_rectangle([100, 14, 390, 46], radius=16, fill=(8, 36, 29, 220), outline=(188, 234, 164, 80))
    draw.text((116, 20), "1. ON-DEVICE SCAM SHIELD", font=F_PILL, fill=(188, 234, 164))

    # Left card: Scam Shield popup warning
    draw.rounded_rectangle([56, 74, 598, 610], radius=16, fill=(250, 249, 242, 255))
    draw.text((88, 102), "SCAM SHIELD · ON-DEVICE CHECK", font=F_PILL, fill=(71, 94, 85))
    draw.line([(88, 134), (566, 134)], fill=(203, 216, 204), width=2)
    draw.text((88, 156), "Incoming message", font=F_SMALL, fill=(71, 94, 85))

    msg_lines = wrap_text(
        draw,
        '“Hi Mum, my phone broke. Can you send £280 to this new account urgently?”',
        font(24, True),
        460,
    )
    y = 190
    for ln in msg_lines:
        draw.text((88, y), ln, font=font(24, True), fill=(23, 54, 46))
        y += 34

    draw.rounded_rectangle([88, 340, 566, 484], radius=10, fill=(251, 239, 211, 255))
    draw.rectangle([88, 340, 95, 484], fill=(172, 116, 23, 255))
    draw.text((112, 358), "Possible impersonation scam", font=font(20, True), fill=(120, 68, 8))
    warn_lines = wrap_text(
        draw,
        "Pause before sending money. Call your relative on a number you already trust.",
        font(17, False),
        436,
    )
    wy = 392
    for ln in warn_lines:
        draw.text((112, wy), ln, font=font(17, False), fill=(71, 52, 24))
        wy += 26

    draw.rounded_rectangle([88, 514, 566, 578], radius=10, fill=(227, 239, 218, 255))
    draw.text((108, 534), "Checked locally on device — raw text is never stored.", font=F_CALLOUT_TITLE, fill=(18, 77, 64))

    # Right card: Portal screenshot preview (proportional 16:10 fit)
    draw.rounded_rectangle([624, 74, 1224, 610], radius=16, fill=(255, 255, 255, 255))
    draw.text((652, 102), "PARENT PORTAL · SCAM & RISK SHIELD", font=F_PILL, fill=(71, 94, 85))
    draw.line([(652, 134), (1196, 134)], fill=(203, 216, 204), width=2)
    risk_img = Image.open(IMG_DIR / "device-policy-risk.png").convert("RGB")
    preview = risk_img.resize((576, 360), Image.LANCZOS)
    frame.paste(preview, (636, 158))
    draw.text(
        (652, 542),
        "Tune alert sensitivity, popup warnings, and battery pause per device.",
        font=F_SMALL,
        fill=(71, 94, 85),
    )

    # Bottom bar
    draw.rounded_rectangle([56, 632, 1224, 704], radius=12, fill=(8, 36, 29, 235), outline=(188, 234, 164, 90))
    draw.rectangle([56, 632, 64, 704], fill=(188, 234, 164, 255))
    draw.text((82, 642), "On-device protection first", font=F_CALLOUT_TITLE, fill=(188, 234, 164))
    draw.text(
        (82, 668),
        "Spots impersonation, fake bank texts & remote-access traps locally — with optional popup warnings.",
        font=F_CALLOUT_BODY,
        fill=(242, 251, 246),
    )

    return frame.convert("RGB")


def render_portal_frame(
    img_cache: dict[str, Image.Image],
    img_path: Path,
    chapter_label: str,
    step_idx: int,
    step_total: int,
    callout_title: str,
    callout_body: str,
    spotlight: dict | None = None,
    cursor_xy: tuple[float, float] | None = None,
    click_progress: float | None = None,
    pan_y: float = 0.0,
) -> Image.Image:
    y0 = max(0.0, min(800.0 - VISIBLE_PORTAL_H, pan_y))
    crop_key = f"{img_path}@{y0:.1f}"
    if crop_key not in img_cache:
        raw_key = str(img_path)
        if raw_key not in img_cache:
            img_cache[raw_key] = Image.open(img_path).convert("RGB")
        src = img_cache[raw_key]
        src_scale = src.width / 1280.0  # 2.0 for 2x retina
        crop_box = (
            0,
            int(round(y0 * src_scale)),
            src.width,
            int(round((y0 + VISIBLE_PORTAL_H) * src_scale)),
        )
        img_cache[crop_key] = src.crop(crop_box).resize((FRAME_W, FRAME_H), Image.LANCZOS)
    cropped = img_cache[crop_key]

    frame = BG_BASE.copy().convert("RGBA")
    draw = ImageDraw.Draw(frame, "RGBA")

    # Top bar
    draw_shield_icon(draw, 72, 28, size=24)
    pw = draw.textlength(chapter_label, font=F_PILL) + 28
    draw.rounded_rectangle([96, 13, 96 + pw, 43], radius=15, fill=(8, 36, 29, 220), outline=(188, 234, 164, 90))
    draw.text((110, 18), chapter_label, font=F_PILL, fill=(188, 234, 164))

    # Progress dots on top-right
    dot_w = 22
    gap = 6
    total_w = step_total * dot_w + (step_total - 1) * gap
    sx = W - 56 - total_w
    for i in range(step_total):
        x = sx + i * (dot_w + gap)
        col = (188, 234, 164, 240) if i == step_idx else (188, 234, 164, 65) if i < step_idx else (255, 255, 255, 40)
        draw.rounded_rectangle([x, 24, x + dot_w, 32], radius=4, fill=col)

    # Browser frame shadow + image
    draw.rounded_rectangle([FRAME_X - 2, FRAME_Y - 2, FRAME_X + FRAME_W + 2, FRAME_Y + FRAME_H + 2], radius=12, fill=(5, 20, 16, 160))
    frame.paste(cropped, (FRAME_X, FRAME_Y))

    # Spotlight overlay inside browser frame
    if spotlight:
        pad = 8
        rx0 = max(FRAME_X, FRAME_X + (spotlight["x"] - pad) * SCALE)
        ry0 = max(FRAME_Y, FRAME_Y + (spotlight["y"] - y0 - pad) * SCALE)
        rx1 = min(FRAME_X + FRAME_W, FRAME_X + (spotlight["x"] + spotlight["w"] + pad) * SCALE)
        ry1 = min(FRAME_Y + FRAME_H, FRAME_Y + (spotlight["y"] + spotlight["h"] - y0 + pad) * SCALE)

        if rx1 > rx0 and ry1 > ry0:
            scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            sdraw = ImageDraw.Draw(scrim, "RGBA")
            sdraw.rectangle([FRAME_X, FRAME_Y, FRAME_X + FRAME_W, FRAME_Y + FRAME_H], fill=(7, 25, 20, 72))
            sdraw.rounded_rectangle([rx0, ry0, rx1, ry1], radius=10, fill=(0, 0, 0, 0))
            frame = Image.alpha_composite(frame, scrim)
            draw = ImageDraw.Draw(frame, "RGBA")
            draw.rounded_rectangle([rx0, ry0, rx1, ry1], radius=10, outline=(188, 234, 164, 255), width=3)

    # Cursor
    if cursor_xy is not None:
        cx = FRAME_X + cursor_xy[0] * SCALE
        cy = FRAME_Y + (cursor_xy[1] - y0) * SCALE
        draw_cursor(frame, cx, cy, click_progress=click_progress)

    # Bottom explanation bar
    draw = ImageDraw.Draw(frame, "RGBA")
    draw.rounded_rectangle([56, 636, 1224, 708], radius=12, fill=(8, 36, 29, 238), outline=(188, 234, 164, 95))
    draw.rectangle([56, 636, 64, 708], fill=(188, 234, 164, 255))
    draw.text((82, 645), callout_title, font=F_CALLOUT_TITLE, fill=(188, 234, 164))
    draw.text((82, 672), callout_body, font=F_CALLOUT_BODY, fill=(242, 251, 246))

    return frame.convert("RGB")


async def synth_voice(text: str, out_mp3: Path) -> float:
    communicate = edge_tts.Communicate(text, VOICE, rate="+2%")
    await communicate.save(str(out_mp3))
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(out_mp3),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(probe.stdout.strip())


def format_vtt_ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    hh = ms // 3_600_000
    mm = (ms % 3_600_000) // 60_000
    ss = (ms % 60_000) // 1000
    rem = ms % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d}.{rem:03d}"


def write_vtt(cues: list[tuple[float, float, str]], out_path: Path) -> None:
    lines = ["WEBVTT", ""]
    for i, (start, end, text) in enumerate(cues, 1):
        lines.append(str(i))
        lines.append(f"{format_vtt_ts(start)} --> {format_vtt_ts(end)}")
        lines.append(text)
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")


@dataclass
class SceneSpec:
    kind: str  # "title" | "scam_split" | "portal"
    chapter: str
    callout_title: str
    callout_body: str
    voice: str
    img_path: Path | None = None
    spotlight: dict | None = None
    cursor_from: tuple[float, float] | None = None
    cursor_to: tuple[float, float] | None = None
    click_at: float | None = None  # 0..1 progress where click ripple fires
    pan_y: float = 0.0
    chapter_key: str | None = None


def encode_voiced_video(
    name: str,
    scenes: list[SceneSpec],
    out_mp4: Path,
    out_vtt: Path,
) -> dict[str, float]:
    img_cache: dict[str, Image.Image] = {}
    audio_files: list[Path] = []
    durations: list[float] = []

    async def synth_all() -> None:
        for i, sc in enumerate(scenes):
            mp3 = AUDIO_DIR / f"{name}_{i:02d}.mp3"
            dur = await synth_voice(sc.voice, mp3)
            audio_files.append(mp3)
            durations.append(dur)

    asyncio.run(synth_all())

    # Compute exact frame counts and audio track assembly
    lead_in = 0.25
    tail_pad = 0.55
    scene_frames: list[int] = []
    chapter_times: dict[str, float] = {}
    vtt_cues: list[tuple[float, float, str]] = []

    t_cursor = 0.0
    for i, (sc, adur) in enumerate(zip(scenes, durations)):
        total_sec = lead_in + adur + tail_pad
        n_frames = max(30, int(round(total_sec * FPS)))
        actual_sec = n_frames / FPS
        if sc.chapter_key and sc.chapter_key not in chapter_times:
            chapter_times[sc.chapter_key] = round(t_cursor, 1)
        vtt_cues.append((t_cursor + lead_in, t_cursor + lead_in + adur, sc.voice))
        scene_frames.append(n_frames)
        t_cursor += actual_sec

    write_vtt(vtt_cues, out_vtt)

    # Build combined WAV audio track matching exact scene lengths
    wav_parts: list[Path] = []
    for i, (mp3, n_frames) in enumerate(zip(audio_files, scene_frames)):
        part_wav = AUDIO_DIR / f"{name}_part_{i:02d}.wav"
        target_dur = n_frames / FPS
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(mp3),
                "-af",
                f"adelay={int(lead_in * 1000)}|{int(lead_in * 1000)},apad=whole_dur={target_dur:.4f}",
                "-t",
                f"{target_dur:.4f}",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(part_wav),
            ],
            check=True,
            capture_output=True,
        )
        wav_parts.append(part_wav)

    concat_txt = AUDIO_DIR / f"{name}_concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in wav_parts), encoding="utf-8")
    full_wav = AUDIO_DIR / f"{name}_full.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(full_wav)],
        check=True,
        capture_output=True,
    )

    # Stream raw RGB24 frames into ffmpeg with smooth 10-frame crossfades
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(full_wav),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-preset",
        "medium",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(out_mp4),
    ]
    err_log_path = AUDIO_DIR / f"{name}_ffmpeg.log"
    with open(err_log_path, "wb") as err_log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err_log)
        assert proc.stdin is not None

        fade_frames = 10
        prev_end_frame: Image.Image | None = None
        total_scenes = len(scenes)

        for idx, (sc, n_frames) in enumerate(zip(scenes, scene_frames)):
            last_frame: Image.Image | None = None
            for f in range(n_frames):
                prog = f / max(1, n_frames - 1)
                if sc.kind == "title":
                    img = render_title_card(sc.callout_title, sc.callout_body, sc.chapter)
                elif sc.kind == "scam_split":
                    img = render_scam_card_scene()
                else:
                    cur_xy = None
                    if sc.cursor_to is not None:
                        c_from = sc.cursor_from or (sc.cursor_to[0] - 120, sc.cursor_to[1] + 90)
                        move_t = ease_in_out(min(1.0, prog / 0.45))
                        cur_xy = (
                            c_from[0] + (sc.cursor_to[0] - c_from[0]) * move_t,
                            c_from[1] + (sc.cursor_to[1] - c_from[1]) * move_t,
                        )
                    click_p = None
                    if sc.click_at is not None and prog >= sc.click_at:
                        cp = (prog - sc.click_at) / 0.16
                        if cp <= 1.0:
                            click_p = cp

                    img = render_portal_frame(
                        img_cache=img_cache,
                        img_path=sc.img_path,  # type: ignore[arg-type]
                        chapter_label=sc.chapter,
                        step_idx=idx,
                        step_total=total_scenes,
                        callout_title=sc.callout_title,
                        callout_body=sc.callout_body,
                        spotlight=sc.spotlight,
                        cursor_xy=cur_xy,
                        click_progress=click_p,
                        pan_y=sc.pan_y,
                    )

                if prev_end_frame is not None and f < fade_frames:
                    alpha = (f + 1) / (fade_frames + 1)
                    out_img = Image.blend(prev_end_frame, img, alpha)
                else:
                    out_img = img
                proc.stdin.write(out_img.tobytes())
                last_frame = out_img
            prev_end_frame = last_frame

        proc.stdin.close()
        ret = proc.wait()
    if ret != 0:
        stderr = err_log_path.read_text(encoding="utf-8", errors="replace") if err_log_path.exists() else ""
        raise RuntimeError(f"ffmpeg failed for {out_mp4}: {stderr}")

    print(f"Built {out_mp4} ({sum(scene_frames)/FPS:.1f}s) chapters={chapter_times}")
    return chapter_times


def encode_scenario_clip(
    name: str,
    steps: list[dict],
    out_mp4: Path,
    out_gif: Path,
) -> None:
    """Build a crisp 30fps silent auto-looping scenario MP4 + regenerated 12fps GIF."""
    img_cache: dict[str, Image.Image] = {}
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-preset",
        "medium",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    err_log_path = AUDIO_DIR / f"{name}_ffmpeg.log"
    with open(err_log_path, "wb") as err_log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err_log)
        assert proc.stdin is not None

        fade_frames = 8
        prev_end: Image.Image | None = None
        total = len(steps)

        for idx, st in enumerate(steps):
            n_frames = int(round(st["duration"] * FPS))
            last_img: Image.Image | None = None
            for f in range(n_frames):
                prog = f / max(1, n_frames - 1)
                cur_xy = None
                if st.get("cursor_to"):
                    c_from = st.get("cursor_from") or (st["cursor_to"][0] - 110, st["cursor_to"][1] + 80)
                    mt = ease_in_out(min(1.0, prog / 0.45))
                    cur_xy = (
                        c_from[0] + (st["cursor_to"][0] - c_from[0]) * mt,
                        c_from[1] + (st["cursor_to"][1] - c_from[1]) * mt,
                    )
                click_p = None
                if st.get("click_at") is not None and prog >= st["click_at"]:
                    cp = (prog - st["click_at"]) / 0.18
                    if cp <= 1.0:
                        click_p = cp

                img = render_portal_frame(
                    img_cache=img_cache,
                    img_path=st["img"],
                    chapter_label=st["chapter"],
                    step_idx=idx,
                    step_total=total,
                    callout_title=st["title"],
                    callout_body=st["body"],
                    spotlight=st.get("spotlight"),
                    cursor_xy=cur_xy,
                    click_progress=click_p,
                    pan_y=st.get("pan_y", 0.0),
                )
                if prev_end is not None and f < fade_frames:
                    out_img = Image.blend(prev_end, img, (f + 1) / (fade_frames + 1))
                else:
                    out_img = img
                proc.stdin.write(out_img.tobytes())
                last_img = out_img
            prev_end = last_img

        proc.stdin.close()
        ret = proc.wait()
    if ret != 0:
        stderr = err_log_path.read_text(encoding="utf-8", errors="replace") if err_log_path.exists() else ""
        raise RuntimeError(f"ffmpeg failed for {out_mp4}: {stderr}")

    # Regenerate clean palette-optimized GIF at 960x540 @ 12fps
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(out_mp4),
            "-vf",
            "fps=12,scale=960:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer",
            str(out_gif),
        ],
        check=True,
        capture_output=True,
    )
    print(f"Built {out_mp4} + {out_gif}")


def main() -> int:
    coords_file = CACHE_DIR / "coords.json"
    if not coords_file.exists():
        print(f"Missing {coords_file}. Run media-src/capture_portal.mjs first.", file=sys.stderr)
        return 1
    c = json.loads(coords_file.read_text(encoding="utf-8"))

    # --- 1. Promo Video ----------------------------------------------------
    promo_scenes = [
        SceneSpec(
            kind="title",
            chapter="SPROUTSHIELD · FAMILY SAFETY",
            callout_title="A heads-up when something feels off.",
            callout_body="Free, open-source safety and scam protection for children, teens, and older relatives.",
            voice="Online scams, harmful sites, and risky messages don't just target kids — they target older relatives too. SproutShield gives your whole family a calm heads-up when something feels off.",
        ),
        SceneSpec(
            kind="scam_split",
            chapter="1. ON-DEVICE SCAM SHIELD",
            callout_title="On-device protection first",
            callout_body="Spots impersonation, fake bank texts & remote-access traps locally.",
            voice="Protection starts right on the phone or PC. Scam Shield spots impersonation, fake bank texts, and remote-access traps locally — showing a calm warning before money is sent, without turning anyone's device into surveillance.",
        ),
        SceneSpec(
            kind="portal",
            chapter="2. RANKED ALERTS & GUIDANCE",
            callout_title="Grouped alerts with practical parent guidance",
            callout_body="Review high-severity warnings, see calm next steps, or block an app in one click.",
            voice="When something needs your attention, the parent portal groups alerts by severity and gives you practical guidance — so a warning starts a conversation, not a panic.",
            img_path=CACHE_DIR / "tour_alert_detail.png",
            spotlight=c["alertDetail"]["drawer"],
            cursor_from=(520, 320),
            cursor_to=(c["alertDetail"]["markReviewedBtn"]["cx"], c["alertDetail"]["markReviewedBtn"]["cy"]),
            click_at=0.6,
        ),
        SceneSpec(
            kind="portal",
            chapter="3. RULES THAT FIT EVERY AGE",
            callout_title="Web filtering, app blocking & bedtime schedules",
            callout_body="Pick a ready-made preset for a child, teen, or older adult — or pause internet in one tap.",
            voice="Set rules that match each person's age across Android and Windows — block unsafe categories or distracting apps, schedule school-night bedtimes, or pause a device's internet in one tap.",
            img_path=CACHE_DIR / "tour_policy_web.png",
            spotlight=c["policyWeb"]["card"],
            cursor_from=(300, 500),
            cursor_to=(c["policyWeb"]["tab"]["cx"], c["policyWeb"]["tab"]["cy"]),
            pan_y=40,
        ),
        SceneSpec(
            kind="portal",
            chapter="4. SCREEN TIME & SAVED PLACES",
            callout_title="Daily usage breakdowns & geofence check-ins",
            callout_body="See where time goes and get arrival or departure alerts for Home, School & Grandma's.",
            voice="Track screen time by app and category, and set up saved places like Home or School for automatic arrival and departure alerts.",
            img_path=CACHE_DIR / "tour_location.png",
            spotlight=c["location"]["mapContainer"],
            cursor_from=(200, 300),
            cursor_to=(540, 380),
            pan_y=60,
        ),
        SceneSpec(
            kind="title",
            chapter="FREE FOREVER · OPEN SOURCE",
            callout_title="Free forever. Self-hosted. Yours to run.",
            callout_body="No ads, no data selling, no lock-in. Available for Android and Windows.",
            voice="SproutShield is free forever, open source, and self-hosted on hardware you control — with no ads and no data selling. Explore the dashboard at sproutshield dot org.",
        ),
    ]
    encode_voiced_video("promo", promo_scenes, VIDEO_DIR / "promo.mp4", VIDEO_DIR / "promo.vtt")

    # --- 2. Parent Portal Tour Video --------------------------------------
    tour_scenes = [
        SceneSpec(
            kind="title",
            chapter="PARENT PORTAL TOUR · MAPLE FAMILY",
            callout_title="Inside the SproutShield parent portal",
            callout_body="A guided walkthrough of every dashboard page using the Maple family demo.",
            voice="Welcome to the SproutShield parent portal. Let's take a quick guided tour of every screen using our Maple family demo.",
            chapter_key="intro",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 1 of 7 · Home Overview",
            callout_title="Home: your two-second daily check-in",
            callout_body="See high-priority alerts at the top, today's screen time, and how many devices are online.",
            voice="Home is your daily summary. High-severity alerts appear right at the top, followed by today's screen time, online devices, and quick links to add a device or check locations.",
            img_path=CACHE_DIR / "tour_home.png",
            spotlight=c["home"]["alertBanner"],
            cursor_from=(400, 420),
            cursor_to=(c["home"]["reviewBtn"]["cx"], c["home"]["reviewBtn"]["cy"]),
            chapter_key="overview",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 2 of 7 · Family & Shared Profiles",
            callout_title="Family: admins, protected members & shared web rules",
            callout_body="Give each person a Child, Teen, or Older Adult role, and reuse Shared Web Profiles across devices.",
            voice="Under Family, you can add co-parents or carers with their own login, manage protected members with Child, Teen, or Older Adult defaults, and create shared web profiles.",
            img_path=CACHE_DIR / "tour_family.png",
            spotlight=c["family"]["membersCard"],
            cursor_from=(300, 120),
            cursor_to=(c["family"]["navLink"]["cx"], c["family"]["navLink"]["cy"]),
            pan_y=120,
            chapter_key="family",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 3 of 7 · Devices & Pairing",
            callout_title="Devices: live protection status & one-step pairing",
            callout_body="Check whether each phone or PC is protected, or click Quick pair code to connect a new device.",
            voice="The Devices page shows every paired Android phone and Windows PC, its protection status, and last check-in. Click Add a device for the guided wizard, or Quick pair code to generate an eight-character code.",
            img_path=CACHE_DIR / "tour_devices.png",
            spotlight=c["devices"]["table"],
            cursor_from=(420, 260),
            cursor_to=(c["devices"]["quickPairBtn"]["cx"], c["devices"]["quickPairBtn"]["cy"]),
            click_at=0.68,
            chapter_key="devices",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 3 of 7 · Quick Pair Code",
            callout_title="Enter the code or scan the QR in the child app",
            callout_body="Codes are generated here in the portal and entered on the phone or Windows setup screen.",
            voice="Just enter that eight-character code — or scan the QR code — inside the SproutShield app on their phone or PC, and the device appears online within seconds.",
            img_path=CACHE_DIR / "tour_pair_modal.png",
            spotlight=c["pairModal"]["modal"],
            cursor_from=(640, 500),
            cursor_to=(c["pairModal"]["doneBtn"]["cx"], c["pairModal"]["doneBtn"]["cy"]),
            pan_y=60,
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 4 of 7 · Safety Rules — Web Safety",
            callout_title="Web Safety: ready-made presets & category filtering",
            callout_body="Click a device to open Safety Rules: pick Strict Child, Balanced Teen, or block custom websites.",
            voice="Click any device to open its Safety Rules. On Web Safety, start with a ready-made setup like Strict Child or Balanced Teen, toggle categories, or add custom blocked and allowed websites.",
            img_path=CACHE_DIR / "tour_policy_web.png",
            spotlight=c["policyWeb"]["card"],
            cursor_from=(400, 380),
            cursor_to=(c["policyWeb"]["tab"]["cx"], c["policyWeb"]["tab"]["cy"]),
            pan_y=40,
            chapter_key="rules",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 4 of 7 · Safety Rules — Screen Time & Apps",
            callout_title="Screen Time & Apps: limits, bedtimes & app blocking",
            callout_body="Pause internet instantly, cap daily hours, set school-night bedtimes, or block distracting apps.",
            voice="The Screen Time tab lets you pause internet immediately, set daily caps, or enable bedtime routines. Next door on the Apps tab, you can block distracting games and social apps on Android and Windows.",
            img_path=CACHE_DIR / "tour_policy_apps.png",
            spotlight=c["policyApps"]["tab"],
            cursor_from=(250, 320),
            cursor_to=(c["policyApps"]["tiktokBtn"]["cx"], c["policyApps"]["tiktokBtn"]["cy"]),
            pan_y=40,
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 4 of 7 · Safety Rules — Scam & Risk Shield",
            callout_title="Scam & Risk Shield: on-device scanning & popup warnings",
            callout_body="Enable calm on-screen scam warnings and tune sensitivity per topic — all checked on-device first.",
            voice="Under Scam and Risk Shield, turn on popup warnings for suspicious messages, tune overall sensitivity, and optionally enable your own AI second-opinion check.",
            img_path=CACHE_DIR / "tour_policy_risk.png",
            spotlight=c["policyRisk"]["card"],
            cursor_from=(300, 420),
            cursor_to=(c["policyRisk"]["tab"]["cx"], c["policyRisk"]["tab"]["cy"]),
            pan_y=80,
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 5 of 7 · Screen Time & Usage",
            callout_title="Screen time & usage: app and category breakdowns",
            callout_body="Filter by person, device, or date range — and block any app straight from the All apps list.",
            voice="The Screen Time page gives you a clear breakdown by app and category across Today, seven days, or thirty days, so you can spot patterns and block an app in one click.",
            img_path=CACHE_DIR / "tour_usage.png",
            spotlight=c["usage"]["summaryGrid"],
            cursor_from=(450, 120),
            cursor_to=(c["usage"]["navLink"]["cx"], c["usage"]["navLink"]["cy"]),
            pan_y=90,
            chapter_key="usage",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 6 of 7 · Reviewing Alerts",
            callout_title="Alerts: filter, inspect details & mark as reviewed",
            callout_body="Repeated detections are grouped automatically; click any alert for Parent guidance and actions.",
            voice="On the Alerts page, enable instant push notifications at the top, filter by severity or device, and click any alert to open its details, read parent guidance, or mark it as reviewed.",
            img_path=CACHE_DIR / "tour_alert_detail.png",
            spotlight=c["alertDetail"]["drawer"],
            cursor_from=(540, 360),
            cursor_to=(c["alertDetail"]["markReviewedBtn"]["cx"], c["alertDetail"]["markReviewedBtn"]["cy"]),
            click_at=0.65,
            chapter_key="alerts",
        ),
        SceneSpec(
            kind="portal",
            chapter="Step 7 of 7 · Location & Saved Places",
            callout_title="Location & Saved Places: live map & geofence alerts",
            callout_body="Add places like Home or School for arrival and departure alerts, plus one-tap child check-ins.",
            voice="Finally, Location and Saved Places shows recent device positions on a map and lets you create geofences around Home, School, or Grandma's for arrival and departure alerts.",
            img_path=CACHE_DIR / "tour_location.png",
            spotlight=c["location"]["mapContainer"],
            cursor_from=(600, 300),
            cursor_to=(c["location"]["addPlaceBtn"]["cx"], c["location"]["addPlaceBtn"]["cy"]),
            pan_y=60,
            chapter_key="location",
        ),
        SceneSpec(
            kind="title",
            chapter="READY TO EXPLORE",
            callout_title="Explore the step-by-step guides below",
            callout_body="Pick any FAQ article below for detailed screenshots, or jump straight into setup.",
            voice="That's the whole parent portal. Scroll down for step-by-step guides on every feature.",
        ),
    ]
    tour_chapters = encode_voiced_video("tour", tour_scenes, VIDEO_DIR / "tour.mp4", VIDEO_DIR / "tour.vtt")
    (CACHE_DIR / "tour_chapters.json").write_text(json.dumps(tour_chapters, indent=2), encoding="utf-8")

    # --- 3. Three 30fps Silent Scenario Clips (+ GIFs) ----------------------
    encode_scenario_clip(
        "app-blocking",
        [
            {
                "img": CACHE_DIR / "app_step1.png",
                "duration": 3.4,
                "chapter": "App Blocking · Step 1 of 3",
                "title": "1. Open Safety Rules → Apps",
                "body": "Pick a Quick block preset (like TikTok) or type any installed app or process name.",
                "spotlight": c["policyApps"]["tiktokBtn"],
                "cursor_from": (240, 360),
                "cursor_to": (c["policyApps"]["tiktokBtn"]["cx"], c["policyApps"]["tiktokBtn"]["cy"]),
                "click_at": 0.65,
                "pan_y": 80,
            },
            {
                "img": CACHE_DIR / "app_step2.png",
                "duration": 3.4,
                "chapter": "App Blocking · Step 2 of 3",
                "title": "2. Review & click Save changes",
                "body": "TikTok is added to the blocked list — click Save changes to push the rule to the device.",
                "spotlight": c["appStep2"]["saveBtn"],
                "cursor_from": (420, 480),
                "cursor_to": (c["appStep2"]["saveBtn"]["cx"], c["appStep2"]["saveBtn"]["cy"]),
                "click_at": 0.65,
                "pan_y": 173,
            },
            {
                "img": CACHE_DIR / "app_step3.png",
                "duration": 3.4,
                "chapter": "App Blocking · Step 3 of 3",
                "title": "3. Rule saved and enforced on device",
                "body": "The Android or Windows agent blocks launches immediately and logs an alert if opened.",
                "spotlight": c["appStep3"]["savedBanner"],
                "cursor_from": (640, 560),
                "cursor_to": (c["appStep3"]["listItem"]["cx"], c["appStep3"]["listItem"]["cy"]),
                "pan_y": 60,
            },
        ],
        VIDEO_DIR / "scenario-app-blocking.mp4",
        IMG_DIR / "policy-appblock.gif",
    )

    encode_scenario_clip(
        "alerts-review",
        [
            {
                "img": CACHE_DIR / "alerts_step1.png",
                "duration": 3.4,
                "chapter": "Reviewing Alerts · Step 1 of 3",
                "title": "1. Open an alert from Needs review",
                "body": "Repeated detections are grouped together; click any alert row to inspect the details.",
                "spotlight": c["alerts"]["firstAlert"],
                "cursor_from": (280, 320),
                "cursor_to": (c["alerts"]["firstAlert"]["cx"], c["alerts"]["firstAlert"]["cy"]),
                "click_at": 0.65,
                "pan_y": 140,
            },
            {
                "img": CACHE_DIR / "alerts_step2.png",
                "duration": 3.8,
                "chapter": "Reviewing Alerts · Step 2 of 3",
                "title": "2. Inspect details & click Mark as reviewed",
                "body": "Check the device, app, and technical details — then mark as reviewed or block the app.",
                "spotlight": c["alertDetail"]["markReviewedBtn"],
                "cursor_from": (620, 380),
                "cursor_to": (c["alertDetail"]["markReviewedBtn"]["cx"], c["alertDetail"]["markReviewedBtn"]["cy"]),
                "click_at": 0.65,
                "pan_y": 0,
            },
            {
                "img": CACHE_DIR / "alerts_step3.png",
                "duration": 3.2,
                "chapter": "Reviewing Alerts · Step 3 of 3",
                "title": "3. Marked as Reviewed",
                "body": "The alert moves out of Needs review so your active queue stays focused.",
                "spotlight": c["alertsStep3"]["queueCard"],
                "cursor_from": (960, 420),
                "cursor_to": (c["alertsStep3"]["queueCard"]["cx"], c["alertsStep3"]["queueCard"]["cy"]),
                "pan_y": 140,
            },
        ],
        VIDEO_DIR / "scenario-alerts-review.mp4",
        IMG_DIR / "alerts-review.gif",
    )

    encode_scenario_clip(
        "geofence-setup",
        [
            {
                "img": CACHE_DIR / "geo_step1.png",
                "duration": 3.2,
                "chapter": "Geofencing · Step 1 of 3",
                "title": "1. Open Saved Places & click + Add Place",
                "body": "Switch to Saved Places on the Location page to manage your family's geofences.",
                "spotlight": c["location"]["addPlaceBtn"],
                "cursor_from": (760, 340),
                "cursor_to": (c["location"]["addPlaceBtn"]["cx"], c["location"]["addPlaceBtn"]["cy"]),
                "click_at": 0.65,
                "pan_y": 40,
            },
            {
                "img": CACHE_DIR / "geo_step2.png",
                "duration": 3.6,
                "chapter": "Geofencing · Step 2 of 3",
                "title": "2. Pick a place, radius & click Save place",
                "body": "Search an address or tap the map, set a 100m–5km radius, and choose Arrival / Departure alerts.",
                "spotlight": c["geoStep2"]["saveBtn"],
                "cursor_from": (840, 420),
                "cursor_to": (c["geoStep2"]["saveBtn"]["cx"], c["geoStep2"]["saveBtn"]["cy"]),
                "click_at": 0.65,
                "pan_y": 173,
            },
            {
                "img": CACHE_DIR / "geo_step3.png",
                "duration": 3.4,
                "chapter": "Geofencing · Step 3 of 3",
                "title": "3. Saved place active on the map",
                "body": "Assigned phones automatically trigger arrival and departure alerts when crossing the circle.",
                "spotlight": c["geoStep3"]["practiceCard"],
                "cursor_from": (720, 460),
                "cursor_to": (c["geoStep3"]["practiceCard"]["cx"], c["geoStep3"]["practiceCard"]["cy"]),
                "pan_y": 140,
            },
        ],
        VIDEO_DIR / "scenario-geofence-setup.mp4",
        IMG_DIR / "geofence-setup.gif",
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
