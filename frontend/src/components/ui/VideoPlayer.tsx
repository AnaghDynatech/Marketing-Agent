import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { Menu } from "@mantine/core";
import {
  IconCheck,
  IconMaximize,
  IconMinimize,
  IconPictureInPictureOff,
  IconPictureInPictureOn,
  IconPlayerPauseFilled,
  IconPlayerPlayFilled,
  IconReload,
  IconRewindBackward10,
  IconRewindBackward5,
  IconRewindForward10,
  IconRewindForward5,
  IconSettings,
  IconVolume,
  IconVolume2,
  IconVolume3,
} from "@tabler/icons-react";
import { formatDuration } from "../../lib/format";

const SPEEDS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
const HIDE_CONTROLS_MS = 2500; // while it plays, the controls hide after this long without the pointer moving
const VOLUME_KEY = "marketing-agent.video-volume"; // the volume is remembered, like YouTube does
const SEEK_ICONS: Record<number, typeof IconRewindForward5> = {
  [-10]: IconRewindBackward10,
  [-5]: IconRewindBackward5,
  5: IconRewindForward5,
  10: IconRewindForward10,
};

type Bezel = { id: number; icon: ReactNode; text?: string };

function clamp(n: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, n));
}

// Elapsed time as the player shows it, in whole seconds gone: 0:07, 1:14.
function clock(seconds: number): string {
  return formatDuration(Math.floor(seconds), "0:00");
}

// The length, rounded as the rest of the app shows it (148.6 s is 2:29).
function length(seconds: number): string {
  return formatDuration(seconds, "0:00");
}

function speedLabel(rate: number): string {
  return rate === 1 ? "Normal" : `${rate}×`;
}

function readVolume(): { volume: number; muted: boolean } | null {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(VOLUME_KEY) ?? "null");
    if (saved && typeof saved === "object" && "volume" in saved && "muted" in saved) {
      const { volume, muted } = saved as { volume: unknown; muted: unknown };
      if (typeof volume === "number" && typeof muted === "boolean") return { volume: clamp(volume, 0, 1), muted };
    }
  } catch {
    // Unreadable: the browser's defaults.
  }
  return null;
}

// How far the video is loaded from where it plays now.
function loadedUntil(video: HTMLVideoElement): number {
  const at = video.currentTime;
  for (let i = 0; i < video.buffered.length; i += 1) {
    if (video.buffered.start(i) <= at + 0.5 && video.buffered.end(i) >= at) return video.buffered.end(i);
  }
  return 0;
}

// Where along a bar the pointer is, 0-1.
function shareAt(bar: HTMLElement | null, clientX: number): number {
  const box = bar?.getBoundingClientRect();
  if (!box || box.width === 0) return 0;
  return clamp((clientX - box.left) / box.width, 0, 1);
}

/**
 * Plays a video with YouTube-style controls: click to play or pause, double-click for full screen; a seek bar that
 * shows what is loaded and the time under the pointer; volume, playback speed, picture-in-picture and full screen;
 * and YouTube's keyboard shortcuts while the player has focus (it takes focus when it opens):
 * Space or K play/pause · J / L back or forward 10 s · ← / → 5 s · ↑ / ↓ volume · M mute · F full screen ·
 * 0-9 jump to 0-90 % · Home / End · < / > slower or faster.
 * While it plays, the controls hide when the pointer, the keyboard and focus rest. Always dark, whatever the app's theme: it sits on the video.
 */
export function VideoPlayer({
  src,
  title,
  quality,
  onError,
}: {
  src: string;
  title: string;
  /** Shown in Settings, such as "1080p". */
  quality?: string | null;
  /** The browser can't play the file. */
  onError: () => void;
}) {
  const rootRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const hideTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const bezelId = useRef(0);

  const [playing, setPlaying] = useState(false);
  const [started, setStarted] = useState(false);
  const [ended, setEnded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [duration, setDuration] = useState(0);
  const [time, setTime] = useState(0);
  const [loaded, setLoaded] = useState(0);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [rate, setRate] = useState(1);
  const [fullscreen, setFullscreen] = useState(false);
  const [pip, setPip] = useState(false);
  const [awake, setAwake] = useState(true);
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrubbing, setScrubbing] = useState(false);
  const [bezel, setBezel] = useState<Bezel | null>(null);

  const canFullscreen = document.fullscreenEnabled;
  const canPip = "pictureInPictureEnabled" in document && document.pictureInPictureEnabled;

  // On open: the remembered volume, and focus for the keyboard shortcuts.
  useEffect(() => {
    const video = videoRef.current;
    const saved = readVolume();
    if (video && saved) {
      video.volume = saved.volume;
      video.muted = saved.muted;
    }
    rootRef.current?.focus({ preventScroll: true });
    return () => clearTimeout(hideTimer.current);
  }, []);

  // While it plays, the time moves every frame, so the seek bar glides instead of ticking.
  useEffect(() => {
    if (!playing) return;
    let frame = requestAnimationFrame(function tick() {
      const video = videoRef.current;
      if (video) setTime(video.currentTime);
      frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [playing]);

  useEffect(() => {
    const root = rootRef.current;
    const video = videoRef.current;
    const onFullscreen = () => setFullscreen(document.fullscreenElement === root);
    const enterPip = () => setPip(true);
    const leavePip = () => setPip(false);
    document.addEventListener("fullscreenchange", onFullscreen);
    video?.addEventListener("enterpictureinpicture", enterPip);
    video?.addEventListener("leavepictureinpicture", leavePip);
    return () => {
      document.removeEventListener("fullscreenchange", onFullscreen);
      video?.removeEventListener("enterpictureinpicture", enterPip);
      video?.removeEventListener("leavepictureinpicture", leavePip);
      if (root && document.fullscreenElement === root) void document.exitFullscreen().catch(() => undefined);
    };
  }, []);

  // A bezel shows for a moment (its fade is CSS; this removes it, also when motion is reduced and nothing fades).
  useEffect(() => {
    if (!bezel) return;
    const timer = setTimeout(() => setBezel(null), 650);
    return () => clearTimeout(timer);
  }, [bezel]);

  function flash(icon: ReactNode, text?: string) {
    bezelId.current += 1;
    setBezel({ id: bezelId.current, icon, text });
  }

  function wake() {
    setAwake(true);
    clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => setAwake(false), HIDE_CONTROLS_MS);
  }

  function rest() {
    clearTimeout(hideTimer.current);
    setAwake(false);
  }

  function togglePlay(withBezel = true) {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused || video.ended) {
      void video.play().catch(() => undefined);
      if (withBezel) flash(<IconPlayerPlayFilled size={30} aria-hidden="true" />);
    } else {
      video.pause();
      if (withBezel) flash(<IconPlayerPauseFilled size={30} aria-hidden="true" />);
    }
  }

  function seekTo(seconds: number) {
    const video = videoRef.current;
    if (!video || !Number.isFinite(video.duration)) return;
    video.currentTime = clamp(seconds, 0, video.duration);
    setTime(video.currentTime);
  }

  function seekBy(seconds: number) {
    const video = videoRef.current;
    if (!video) return;
    seekTo(video.currentTime + seconds);
    const Icon = SEEK_ICONS[seconds];
    if (Icon) flash(<Icon size={30} stroke={1.75} aria-hidden="true" />);
  }

  function setVolumeTo(next: number) {
    const video = videoRef.current;
    if (!video) return;
    video.volume = clamp(next, 0, 1);
    video.muted = video.volume === 0;
  }

  function changeVolumeBy(step: number) {
    const video = videoRef.current;
    if (!video) return;
    const next = clamp((video.muted ? 0 : video.volume) + step, 0, 1);
    setVolumeTo(next);
    const Icon = next === 0 ? IconVolume3 : next < 0.5 ? IconVolume2 : IconVolume;
    flash(<Icon size={30} stroke={1.75} aria-hidden="true" />, `${Math.round(next * 100)}%`);
  }

  function toggleMute() {
    const video = videoRef.current;
    if (!video) return;
    if (video.muted || video.volume === 0) {
      video.muted = false;
      if (video.volume === 0) video.volume = 0.5;
      flash(<IconVolume size={30} stroke={1.75} aria-hidden="true" />);
    } else {
      video.muted = true;
      flash(<IconVolume3 size={30} stroke={1.75} aria-hidden="true" />);
    }
  }

  function setSpeed(next: number) {
    const video = videoRef.current;
    if (!video) return;
    video.playbackRate = next;
    flash(null, speedLabel(next));
  }

  function stepSpeed(direction: 1 | -1) {
    const index = SPEEDS.indexOf(rate);
    const next = SPEEDS[clamp((index === -1 ? SPEEDS.indexOf(1) : index) + direction, 0, SPEEDS.length - 1)];
    if (next !== rate) setSpeed(next);
  }

  function toggleFullscreen() {
    const root = rootRef.current;
    if (!root || !canFullscreen) return;
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    else void root.requestFullscreen().catch(() => undefined);
  }

  function togglePip() {
    const video = videoRef.current;
    if (!video || !canPip) return;
    const change: Promise<unknown> = document.pictureInPictureElement
      ? document.exitPictureInPicture()
      : video.requestPictureInPicture();
    void change.catch(() => undefined);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target as HTMLElement;
    if (target.closest('[role="menu"]')) return; // the Settings menu has its own keys
    // Space and Enter press a focused button.
    if ((event.key === " " || event.key === "Enter") && target.closest("button, a")) return;
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    switch (key) {
      case " ":
      case "k":
        togglePlay();
        break;
      case "j":
        seekBy(-10);
        break;
      case "l":
        seekBy(10);
        break;
      case "ArrowLeft":
        seekBy(-5);
        break;
      case "ArrowRight":
        seekBy(5);
        break;
      case "ArrowUp":
        changeVolumeBy(0.05);
        break;
      case "ArrowDown":
        changeVolumeBy(-0.05);
        break;
      case "m":
        toggleMute();
        break;
      case "f":
        toggleFullscreen();
        break;
      case "Home":
        seekTo(0);
        break;
      case "End":
        seekTo(duration);
        break;
      case ">":
        stepSpeed(1);
        break;
      case "<":
        stepSpeed(-1);
        break;
      default:
        if (/^[0-9]$/.test(key)) seekTo((duration * Number(key)) / 10);
        else return;
    }
    event.preventDefault();
  }

  const showControls = !playing || awake || menuOpen || scrubbing;
  const quiet = muted || volume === 0;
  const VolumeIcon = quiet ? IconVolume3 : volume < 0.5 ? IconVolume2 : IconVolume;

  let center: ReactNode = null;
  if (pip) {
    center = <span className="ui-player-message">Playing in picture-in-picture</span>;
  } else if (ended) {
    center = (
      <button type="button" className="ui-player-big" aria-label="Replay" onClick={() => togglePlay(false)}>
        <IconReload size={30} stroke={2} aria-hidden="true" />
      </button>
    );
  } else if (loading) {
    center = <span className="ui-player-spinner" aria-label="Loading" role="status" />;
  } else if (!started && !playing) {
    // The browser didn't let it start by itself.
    center = (
      <button type="button" className="ui-player-big" aria-label="Play" onClick={() => togglePlay(false)}>
        <IconPlayerPlayFilled size={30} aria-hidden="true" />
      </button>
    );
  }

  return (
    <div
      ref={rootRef}
      className="ui-player"
      role="group"
      aria-roledescription="video player"
      aria-label={title}
      tabIndex={0}
      data-controls={showControls || undefined}
      data-fullscreen={fullscreen || undefined}
      onKeyDownCapture={wake}
      onKeyDown={onKeyDown}
      onPointerMove={wake}
      onPointerLeave={rest}
    >
      {/* Clicking the picture plays or pauses it, as Space and K do. */}
      {/* oxlint-disable-next-line jsx-a11y/media-has-caption -- YouTube's own video; there are no caption files to add */}
      <video
        ref={videoRef}
        className="ui-player-video"
        src={src}
        autoPlay
        playsInline
        preload="metadata"
        onClick={() => togglePlay()}
        onDoubleClick={toggleFullscreen}
        onPlay={() => {
          setPlaying(true);
          setEnded(false);
        }}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false);
          setEnded(true);
        }}
        onPlaying={() => {
          setStarted(true);
          setLoading(false);
        }}
        onWaiting={() => setLoading(true)}
        onCanPlay={() => setLoading(false)}
        onLoadedMetadata={(e) => setDuration(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)}
        onDurationChange={(e) => setDuration(Number.isFinite(e.currentTarget.duration) ? e.currentTarget.duration : 0)}
        onTimeUpdate={(e) => {
          setTime(e.currentTarget.currentTime);
          setLoaded(loadedUntil(e.currentTarget));
        }}
        onProgress={(e) => setLoaded(loadedUntil(e.currentTarget))}
        onSeeked={(e) => setTime(e.currentTarget.currentTime)}
        onVolumeChange={(e) => {
          const { volume: v, muted: m } = e.currentTarget;
          setVolume(v);
          setMuted(m);
          try {
            localStorage.setItem(VOLUME_KEY, JSON.stringify({ volume: v, muted: m }));
          } catch {
            // Not remembered; it still plays.
          }
        }}
        onRateChange={(e) => setRate(e.currentTarget.playbackRate)}
        onError={onError}
      />

      <div className="ui-player-top" aria-hidden="true">
        {title}
      </div>

      {center && <div className="ui-player-center">{center}</div>}

      {bezel && (
        <div key={bezel.id} className="ui-player-bezel" aria-hidden="true">
          {bezel.icon}
          {bezel.text && <span>{bezel.text}</span>}
        </div>
      )}

      {/* Every key and every move of focus shows the controls for a while, as the pointer does. */}
      <div className="ui-player-chrome" onFocus={wake}>
        <SeekBar duration={duration} time={time} loaded={loaded} onSeek={seekTo} onScrubbing={setScrubbing} />
        <div className="ui-player-bar">
          <div className="ui-player-group">
            <PlayerButton
              label={playing ? "Pause" : ended ? "Replay" : "Play"}
              shortcut="k"
              align="start"
              onClick={() => togglePlay(false)}
            >
              {playing ? (
                <IconPlayerPauseFilled size={22} aria-hidden="true" />
              ) : ended ? (
                <IconReload size={22} stroke={2} aria-hidden="true" />
              ) : (
                <IconPlayerPlayFilled size={22} aria-hidden="true" />
              )}
            </PlayerButton>
            <div className="ui-player-volume">
              <PlayerButton label={quiet ? "Unmute" : "Mute"} shortcut="m" onClick={toggleMute}>
                <VolumeIcon size={22} stroke={1.75} aria-hidden="true" />
              </PlayerButton>
              <VolumeSlider value={quiet ? 0 : volume} onChange={setVolumeTo} />
            </div>
            <span className="ui-player-time">
              {ended ? length(duration) : clock(time)} / {length(duration)}
            </span>
          </div>
          <div className="ui-player-group">
            <Menu
              opened={menuOpen}
              onChange={setMenuOpen}
              position="top-end"
              offset={10}
              withinPortal={false}
              classNames={{ dropdown: "ui-player-menu" }}
            >
              <Menu.Target>
                <button type="button" className="ui-player-btn" aria-label="Settings" data-tip="Settings">
                  <IconSettings size={22} stroke={1.75} aria-hidden="true" />
                </button>
              </Menu.Target>
              <Menu.Dropdown>
                {quality && (
                  <div className="ui-player-menu-row">
                    <span>Quality</span>
                    <span className="ui-player-menu-value">{quality}</span>
                  </div>
                )}
                <Menu.Label>Playback speed</Menu.Label>
                {SPEEDS.map((s) => (
                  <Menu.Item
                    key={s}
                    onClick={() => setSpeed(s)}
                    aria-current={s === rate || undefined}
                    rightSection={s === rate ? <IconCheck size={16} stroke={2} aria-hidden="true" /> : null}
                  >
                    {speedLabel(s)}
                  </Menu.Item>
                ))}
              </Menu.Dropdown>
            </Menu>
            {canPip && (
              <PlayerButton
                label={pip ? "Exit picture-in-picture" : "Picture-in-picture"}
                className="ui-player-pip"
                align={canFullscreen ? undefined : "end"}
                onClick={togglePip}
              >
                {pip ? (
                  <IconPictureInPictureOff size={22} stroke={1.75} aria-hidden="true" />
                ) : (
                  <IconPictureInPictureOn size={22} stroke={1.75} aria-hidden="true" />
                )}
              </PlayerButton>
            )}
            {canFullscreen && (
              <PlayerButton
                label={fullscreen ? "Exit full screen" : "Full screen"}
                shortcut="f"
                align="end"
                onClick={toggleFullscreen}
              >
                {fullscreen ? (
                  <IconMinimize size={22} stroke={1.75} aria-hidden="true" />
                ) : (
                  <IconMaximize size={22} stroke={1.75} aria-hidden="true" />
                )}
              </PlayerButton>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// An icon button of the control bar, with its tooltip ("Pause (k)") above it.
function PlayerButton({
  label,
  shortcut,
  align,
  className,
  onClick,
  children,
}: {
  label: string;
  shortcut?: string;
  /** Tooltip edge for the first and last buttons, so it stays inside the player. */
  align?: "start" | "end";
  className?: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      className={className ? `ui-player-btn ${className}` : "ui-player-btn"}
      aria-label={label}
      aria-keyshortcuts={shortcut}
      data-tip={shortcut ? `${label} (${shortcut})` : label}
      data-tip-align={align}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

// The seek bar: played, loaded, the time under the pointer; drag to scrub. Its keys are the player's (← → Home End).
function SeekBar({
  duration,
  time,
  loaded,
  onSeek,
  onScrubbing,
}: {
  duration: number;
  time: number;
  loaded: number;
  onSeek: (seconds: number) => void;
  onScrubbing: (scrubbing: boolean) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const [hover, setHover] = useState<number | null>(null); // share of the bar under the pointer
  const share = (seconds: number) => (duration > 0 ? clamp(seconds / duration, 0, 1) : 0);

  function stop(event: PointerEvent<HTMLDivElement>) {
    if (!dragging.current) return;
    dragging.current = false;
    onScrubbing(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
    if (event.pointerType !== "mouse") setHover(null);
  }

  return (
    <div
      ref={ref}
      className="ui-player-seek"
      role="slider"
      tabIndex={0}
      aria-label="Seek"
      aria-valuemin={0}
      aria-valuemax={Math.floor(duration)}
      aria-valuenow={Math.floor(time)}
      aria-valuetext={`${clock(time)} of ${length(duration)}`}
      data-active={hover !== null || undefined}
      style={{ "--played": share(time), "--loaded": share(loaded), "--hover": hover ?? 0 } as CSSProperties}
      onPointerDown={(event) => {
        if (duration <= 0 || event.button !== 0) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        dragging.current = true;
        onScrubbing(true);
        const at = shareAt(ref.current, event.clientX);
        setHover(at);
        onSeek(at * duration);
      }}
      onPointerMove={(event) => {
        const at = shareAt(ref.current, event.clientX);
        setHover(at);
        if (dragging.current) onSeek(at * duration);
      }}
      onPointerUp={stop}
      onPointerCancel={stop}
      onPointerLeave={() => {
        if (!dragging.current) setHover(null);
      }}
    >
      <div className="ui-player-seek-track">
        <div className="ui-player-seek-fill ui-player-seek-loaded" />
        <div className="ui-player-seek-fill ui-player-seek-hover" />
        <div className="ui-player-seek-fill ui-player-seek-played" />
      </div>
      <div className="ui-player-seek-thumb" />
      {hover !== null && duration > 0 && (
        <div className="ui-player-seek-tip" aria-hidden="true">
          {clock(hover * duration)}
        </div>
      )}
    </div>
  );
}

// The volume slider: opens beside the mute button on hover or focus, like YouTube's.
function VolumeSlider({ value, onChange }: { value: number; onChange: (volume: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const percent = Math.round(value * 100);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    let next: number;
    if (event.key === "ArrowRight" || event.key === "ArrowUp") next = value + 0.05;
    else if (event.key === "ArrowLeft" || event.key === "ArrowDown") next = value - 0.05;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = 1;
    else return;
    event.preventDefault();
    event.stopPropagation(); // here the arrows change the volume, not the time
    onChange(clamp(next, 0, 1));
  }

  function stop(event: PointerEvent<HTMLDivElement>) {
    dragging.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  return (
    <div
      ref={ref}
      className="ui-player-volume-slider"
      role="slider"
      tabIndex={0}
      aria-label="Volume"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      aria-valuetext={`${percent}%`}
      style={{ "--volume": value } as CSSProperties}
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        dragging.current = true;
        onChange(shareAt(ref.current?.firstElementChild as HTMLElement | null, event.clientX));
      }}
      onPointerMove={(event) => {
        if (dragging.current) onChange(shareAt(ref.current?.firstElementChild as HTMLElement | null, event.clientX));
      }}
      onPointerUp={stop}
      onPointerCancel={stop}
    >
      <div className="ui-player-volume-track">
        <div className="ui-player-volume-fill" />
      </div>
      <div className="ui-player-volume-thumb" />
    </div>
  );
}
