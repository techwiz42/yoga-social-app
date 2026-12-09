import json
import subprocess

from social_app.media_store import add_voiceover, save_voiceover, video_size, voiceover_path


def make(path, *args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(path)], check=True)
    return path


def streams(data: bytes, tmp_path) -> list[str]:
    path = tmp_path / "check.mp4"
    path.write_bytes(data)
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return sorted(s["codec_type"] for s in json.loads(out)["streams"])


def recording(tmp_path, seconds):
    return make(tmp_path / "voice.webm", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                "-c:a", "libopus").read_bytes()


def silent_video(tmp_path, seconds):
    return make(tmp_path / "video.mp4", "-f", "lavfi", "-i", f"color=c=blue:s=64x80:d={seconds}",
                "-pix_fmt", "yuv420p").read_bytes()


def length(data, tmp_path):
    path = tmp_path / "length.mp4"
    path.write_bytes(data)
    return video_size(path)[0]


def test_recording_is_stored_and_cut_to_the_limit(tmp_path):
    name, seconds = save_voiceover(str(tmp_path), 7, recording(tmp_path, 5), 3.0)
    assert name.startswith("post-7-") and voiceover_path(str(tmp_path), name).exists()
    assert 2.8 < seconds < 3.2


def test_video_keeps_its_length_and_gains_sound(tmp_path):
    name, _ = save_voiceover(str(tmp_path), 1, recording(tmp_path, 2), 60)
    voice = voiceover_path(str(tmp_path), name)
    out = add_voiceover(silent_video(tmp_path, 4), voice)
    assert streams(out, tmp_path) == ["audio", "video"]
    assert 3.8 < length(out, tmp_path) < 4.2
    # A video that already has sound is mixed with the voice, not given a second track.
    assert streams(add_voiceover(out, voice), tmp_path) == ["audio", "video"]


def test_still_reel_is_repeated_to_fit_the_voice(tmp_path):
    name, _ = save_voiceover(str(tmp_path), 1, recording(tmp_path, 6), 60)
    out = add_voiceover(silent_video(tmp_path, 2), voiceover_path(str(tmp_path), name), loop_video=True)
    assert 5.7 < length(out, tmp_path) < 6.4
