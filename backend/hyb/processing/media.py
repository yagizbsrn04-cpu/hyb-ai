"""Audio and video: probing, normalising, scene detection, frames, speech recognition."""
import json
import re
from pathlib import Path
from typing import Any

from .. import isolate
from ..config import get_settings
from ..errors import NoModel, ToolError
from ..providers import router

STT_CHUNK_S = 600


async def probe(path: Path) -> dict[str, Any]:
    r = await isolate.run_media(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                                inputs=[path], seconds=60)
    try:
        data = json.loads(r.out)
        streams = data["streams"]
    except (ValueError, KeyError):
        raise ToolError("The media file is damaged or not supported.", code="processing_failed") from None
    # Cover art is stored as a video stream in audio files.
    video = next((s for s in streams if s["codec_type"] == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    durations = [data["format"].get("duration"), *(s.get("duration") for s in streams)]
    seconds = next((float(d) for d in durations if d and d != "N/A"), 0.0)
    out: dict[str, Any] = {"duration_s": round(seconds, 2), "has_audio": audio is not None, "has_video": video is not None}
    if audio:
        out |= {"audio_codec": audio.get("codec_name"), "sample_rate": int(audio.get("sample_rate") or 0),
                "channels": audio.get("channels")}
    if video:
        num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
        out |= {"video_codec": video.get("codec_name"), "width": video.get("width"), "height": video.get("height"),
                "fps": round(float(num) / float(den or 1), 2) if float(den or 1) else 0}
    return out


async def _ffmpeg(args: list[str], src: Path, workdir: Path, seconds: int = 1800) -> bytes:
    r = await isolate.run_media(["ffmpeg", "-nostdin", "-hide_banner", "-y", *args], inputs=[src], workdir=workdir, seconds=seconds)
    if r.timed_out:
        raise ToolError("Media processing took too long and was stopped.", code="timeout")
    if r.code != 0:
        raise ToolError("The media file could not be decoded.", code="processing_failed")
    return r.err


async def speech_to_text(src: Path, duration_s: float, ctx: router.CallContext, workdir: Path,
                         progress: Any = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Transcribe in chunks so that length is limited by configuration, not by a provider's upload limit."""
    use_builtin = False
    try:
        await router.candidates(ctx.owner_id, {"stt"})
    except NoModel:
        if not builtin_stt_available():
            raise NoModel("No speech recognition model is configured. Add one in the Model Hub.") from None
        use_builtin = True
    segments: list[dict[str, Any]] = []
    info: dict[str, Any] = {"engine": "builtin-basic-english" if use_builtin else None, "language": "en" if use_builtin else None}
    start = 0
    total = max(duration_s, 0.1)
    while start < total:
        if progress:
            await progress(f"transcribing {int(100 * start / total)}%")
        wav = workdir / f"a{start}.{'wav' if use_builtin else 'mp3'}"
        codec = ["-c:a", "pcm_s16le"] if use_builtin else ["-c:a", "libmp3lame", "-b:a", "48k"]
        await _ffmpeg(["-ss", str(start), "-t", str(STT_CHUNK_S), "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", *codec, str(wav)],
                      src, workdir)
        if use_builtin:
            segments += await isolate.run_worker("transcribe_builtin", {"path": str(wav), "offset_ms": start * 1000},
                                                 files=[], workdir=workdir, seconds=1200)
        else:
            t, model = await router.transcribe(ctx, wav.read_bytes(), wav.name)
            info["engine"], info["language"] = model.model, info["language"] or t.language
            chunk_end = int(min(total, start + STT_CHUNK_S) * 1000)
            for s in t.segments:
                # Without timestamps from the model, only the chunk's own range is known.
                timed = s["start_ms"] is not None
                segments.append({**s, "start_ms": start * 1000 + (s["start_ms"] if timed else 0),
                                 "end_ms": start * 1000 + s["end_ms"] if timed else chunk_end})
        wav.unlink(missing_ok=True)
        start += STT_CHUNK_S
    info["speakers"] = sorted({s["speaker"] for s in segments if s.get("speaker")})
    return segments, info


def builtin_stt_available() -> bool:
    from importlib.util import find_spec
    return find_spec("pocketsphinx") is not None


async def scene_times(src: Path, workdir: Path, threshold: float = 0.3) -> list[float]:
    err = await _ffmpeg(["-i", str(src), "-an", "-vf", f"scale=320:-2,select='gt(scene,{threshold})',metadata=print:file={workdir}/scenes.txt",
                         "-f", "null", "-"], src, workdir)
    del err
    listing = workdir / "scenes.txt"
    text = listing.read_text(errors="replace") if listing.exists() else ""
    return [float(t) for t in re.findall(r"pts_time:([\d.]+)", text)]


def sample_times(duration: float, scenes: list[float], interval: float, max_frames: int) -> list[float]:
    """The start, just after each scene change, and regular steps. Evenly thinned when over the limit."""
    times = [0.0, *(min(s + 0.4, max(0.0, duration - 0.1)) for s in scenes)]
    t = interval
    while t < duration:
        if all(abs(t - x) > interval / 2 for x in times):
            times.append(t)
        t += interval
    times = sorted({round(x, 2) for x in times})
    if len(times) > max_frames:
        step = len(times) / max_frames
        times = [times[int(i * step)] for i in range(max_frames)]
    return times


async def extract_frame(src: Path, at: float, out: Path, workdir: Path) -> bool:
    await _ffmpeg(["-ss", f"{at:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale='min(1024,iw)':-2", "-q:v", "4", str(out)],
                  src, workdir, seconds=120)
    return out.exists() and out.stat().st_size > 0


async def synthesize_builtin(text: str, lang: str) -> bytes:
    from ..storage import workspace
    with workspace() as w:
        (w / "in.txt").write_text(text, encoding="utf-8")
        r = await isolate.run_media(["espeak-ng", "-v", "tr" if lang == "tr" else "en", "-f", str(w / "in.txt"), "-w", str(w / "o.wav")],
                                    inputs=[], workdir=w, seconds=get_settings().sandbox_seconds)
        if r.code != 0 or not (w / "o.wav").exists():
            raise ToolError("Speech could not be generated.", code="processing_failed")
        return (w / "o.wav").read_bytes()
