import { useEffect, useRef, useState, type RefObject } from "react";
import { api, uploadVoiceover, type Post } from "./api";
import { errorText, Notice } from "./components";

const MAX_SECONDS = 60;

interface Props {
  post: Post;
  isPhoto: boolean;
  // The post's video preview, played silently while recording so the speaker can follow the picture.
  video: RefObject<HTMLVideoElement | null>;
  onChanged: (done: string) => Promise<void>;
}

export function VoiceOver({ post, isPhoto, video, onChanged }: Props) {
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [limit, setLimit] = useState(MAX_SECONDS);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const keep = useRef(false);
  const timer = useRef<number | undefined>(undefined);

  function finish(save: boolean) {
    keep.current = save;
    if (recorder.current && recorder.current.state !== "inactive") recorder.current.stop();
  }

  // Leaving the page throws the recording away and releases the microphone.
  useEffect(() => () => finish(false), []);

  async function start() {
    setError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setError("This browser cannot record sound.");
      return;
    }
    setBusy("Waiting for the microphone…");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setError("The microphone could not be used. Allow microphone access for this site and try again.");
      setBusy(null);
      return;
    }
    setBusy(null);

    const player = video.current;
    // A real video sets the longest recording; a photo, or a reel made from one, can run to the limit.
    const own = !isPhoto && !post.reel_from_photo ? player?.duration : undefined;
    const seconds = own && Number.isFinite(own) ? Math.min(own, MAX_SECONDS) : MAX_SECONDS;
    const chunks: Blob[] = [];
    const next = new MediaRecorder(stream);
    next.ondataavailable = (event) => chunks.push(event.data);
    next.onstop = () => {
      window.clearInterval(timer.current);
      stream.getTracks().forEach((track) => track.stop());
      if (player) {
        player.pause();
        player.muted = false;
      }
      setRecording(false);
      if (keep.current) void save(new Blob(chunks, { type: next.mimeType }));
    };
    recorder.current = next;
    keep.current = false;
    if (player) {
      player.muted = true;
      player.currentTime = 0;
      void player.play().catch(() => {});
    }
    next.start();
    const began = Date.now();
    setLimit(seconds);
    setElapsed(0);
    setRecording(true);
    timer.current = window.setInterval(() => {
      const passed = (Date.now() - began) / 1000;
      setElapsed(passed);
      if (passed >= seconds) finish(true);
    }, 200);
  }

  async function save(blob: Blob) {
    setBusy(isPhoto ? "Saving your voice-over and making your Reel… this can take a minute" : "Saving your voice-over…");
    try {
      await uploadVoiceover(post.id, blob);
      await onChanged(isPhoto ? "Voice-over saved; the picture is now a Reel." : "Voice-over saved.");
    } catch (e) {
      setError(`The voice-over was not saved: ${errorText(e)}`);
    } finally {
      setBusy(null);
    }
  }

  async function remove() {
    if (!window.confirm("Delete this voice-over? It cannot be brought back.")) return;
    setError(null);
    setBusy("Deleting the voice-over…");
    try {
      await api.deleteVoiceover(post.id);
      await onChanged("Voice-over deleted.");
    } catch (e) {
      setError(`The voice-over was not deleted: ${errorText(e)}`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="voice-over">
      <p className="small">Voice-over: {post.voiceover ? "recorded" : "none"}</p>
      <div className="toolbar">
        {recording ? (
          <>
            <span role="status">Recording {Math.floor(elapsed)}s of {Math.floor(limit)}s</span>
            <button className="good compact" onClick={() => finish(true)}>Stop and save</button>
            <button className="compact" onClick={() => finish(false)}>Cancel</button>
          </>
        ) : (
          <>
            <button className="compact" disabled={busy !== null} onClick={start}>Record voice-over</button>
            {post.voiceover && (
              <button className="danger compact" disabled={busy !== null} onClick={remove}>Delete voice-over</button>
            )}
          </>
        )}
      </div>
      {busy && <p className="muted small" role="status">{busy}</p>}
      {error && <Notice tone="error">{error}</Notice>}
    </div>
  );
}
