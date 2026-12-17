import time
import threading
import numpy as np
import serial
import sounddevice as sd
import soundfile as sf
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from pedalboard import Pedalboard, PitchShift, Reverb

# ---------------- SETTINGS (tweak these) ----------------
PORT = "COM3"
BAUD = 9600
SR = 44100
INPUT_DEVICE = 1       # Intel mic array (MME). If it errors, run print(sd.query_devices())
OUTPUT_DEVICE = None   # None = Windows default speakers
BLOCK = 1024
DRY_LEVEL = 0.7        # your voice
LAYER_LEVEL = 0.25     # each harmony when its pad is held
RAMP_SECONDS = 0.05    # fade in/out time, stops clicks
LOOP = True            # True = loop forever, False = play once then stop
REVERB_ROOM = 0.25     # bigger = bigger space
REVERB_WET = 0.15      # how much reverb you hear (0 = none)
TAIL_SECONDS = 1.0     # silence added at the end so the reverb tail isn't cut off

# visual settings
VIZ_SECONDS = 4        # seconds of history shown on the spectrogram
FMAX = 4000            # top of the frequency axis (Hz)
N_FFT = 4096           # window length: bigger = sharper frequency lines, blurrier in time
HOP = 1024             # step between windows
SPEC_DB_MIN = -90      # colour scale floor (raise toward -70 if it looks too noisy)
SPEC_DB_MAX = -20      # colour scale top
UPDATE_MS = 80         # screen refresh interval; raise to 120 if the audio crackles

# One entry per pad, in pin order: (name, semitones).
PRESETS = {
    "1": ("Triad demo (hold one note)", [
        ("major 3rd above", 3.86),
        ("5th above", 7.02),
        ("major 7th above", 10.88),
        ("minor 3rd above", 3.16),
    ]),
    "2": ("Sound of Silence", [
        ("minor 3rd above", 3.16),
        ("5th above", 7.02),
        ("4th below", -4.98),
        ("octave above", 12.0),
    ]),
    "3": ("Titanium", [
        ("octave above", 12.0),
        ("octave below", -12.0),
        ("major 3rd above", 3.86),
        ("5th above", 7.02),
    ]),
}

print("Pick a preset:")
for k, (title, _) in PRESETS.items():
    print(f"  {k}: {title}")
preset_key = input("Preset number: ").strip() or "1"
PRESET_TITLE, PADS = PRESETS[preset_key]
# --------------------------------------------------------

def record():
    chunks = []
    def cb(indata, frames, t, status):
        chunks.append(indata.copy())
    print("Recording... sing, then press Enter to stop.")
    with sd.InputStream(device=INPUT_DEVICE, channels=1, samplerate=SR, callback=cb):
        input()
    audio = np.concatenate(chunks)[:, 0].astype(np.float32)
    sf.write("my_recording.wav", audio, SR)
    print(f"Saved my_recording.wav ({len(audio)/SR:.1f} s)")
    return audio

choice = input("Press Enter to record a new take, or type r to reuse my_recording.wav: ").strip().lower()
if choice == "r":
    audio, _ = sf.read("my_recording.wav", dtype="float32")
    if audio.ndim > 1:
        audio = audio[:, 0]
    audio = np.ascontiguousarray(audio, dtype=np.float32)
else:
    audio = record()

# add silence at the end so the reverb tail has room to ring out
audio = np.concatenate([audio, np.zeros(int(TAIL_SECONDS * SR), dtype=np.float32)])
n = len(audio)

reverb = Pedalboard([Reverb(room_size=REVERB_ROOM, wet_level=REVERB_WET,
                            dry_level=1.0 - REVERB_WET)])

def fit(x):
    x = np.ascontiguousarray(x, dtype=np.float32)[:n]
    if len(x) < n:
        x = np.pad(x, (0, n - len(x)))
    return x

print("Rendering voice and harmony layers with reverb...")
dry = fit(reverb(audio, SR))
layers = []
for name, semis in PADS:
    shifted = fit(Pedalboard([PitchShift(semitones=semis)])(audio, SR))
    layers.append(fit(reverb(shifted, SR)))
    print("  done:", name)

# ---- shared stop flag ----
stop_event = threading.Event()

def wait_for_enter():
    input()
    stop_event.set()

# ---- serial reader (background thread) ----
targets = [0.0] * len(PADS)

def read_serial():
    ser = serial.Serial(PORT, BAUD, timeout=1)
    time.sleep(2)  # Arduino resets when the port opens
    ser.reset_input_buffer()
    while not stop_event.is_set():
        line = ser.readline().decode(errors="ignore").strip()
        parts = line.split(",")
        if len(parts) == len(PADS) and all(p in ("0", "1") for p in parts):
            for i, p in enumerate(parts):
                targets[i] = float(p)
    ser.close()

threading.Thread(target=read_serial, daemon=True).start()

# ---- rolling buffer of the output, for the spectrogram ----
viz_len = int(VIZ_SECONDS * SR)
viz_buf = np.zeros(viz_len, dtype=np.float32)

# ---- playback with live gain control ----
pos = 0
gains = np.zeros(len(PADS), dtype=np.float32)

def callback(outdata, frames, t, status):
    global pos, gains
    raw = pos + np.arange(frames)
    if LOOP:
        idx = raw % n
        valid = 1.0
    else:
        valid = (raw < n).astype(np.float32)
        idx = np.minimum(raw, n - 1)

    mix = dry[idx] * DRY_LEVEL
    tgt = np.array(targets, dtype=np.float32)
    step = frames / (RAMP_SECONDS * SR)
    new = gains + np.clip(tgt - gains, -step, step)
    ramp = np.linspace(0, 1, frames, endpoint=False, dtype=np.float32)
    for i, layer in enumerate(layers):
        g = gains[i] + (new[i] - gains[i]) * ramp
        mix += layer[idx] * g * LAYER_LEVEL
    gains = new

    pos += frames
    if LOOP:
        pos %= n
    elif pos >= n:
        stop_event.set()

    out = np.clip(mix * valid, -1.0, 1.0).astype(np.float32)
    outdata[:, 0] = out

    # feed the display
    viz_buf[:-frames] = viz_buf[frames:]
    viz_buf[-frames:] = out

# ---- spectrogram maths (short-time Fourier transform) ----
window = np.hanning(N_FFT).astype(np.float32)
freqs = np.fft.rfftfreq(N_FFT, 1 / SR)
keep = freqs <= FMAX

def compute_spec(sig):
    frames = np.lib.stride_tricks.sliding_window_view(sig, N_FFT)[::HOP]
    spec = np.abs(np.fft.rfft(frames * window, axis=1))[:, keep] / (window.sum() / 2)
    return (20 * np.log10(spec + 1e-10)).T      # shape: (frequency bins, time frames)

n_frames = 1 + (viz_len - N_FFT) // HOP

# ---- the window ----
plt.style.use("dark_background")
fig, (ax_spec, ax_pads) = plt.subplots(
    2, 1, figsize=(11, 7), gridspec_kw={"height_ratios": [3, 1]})
fig.suptitle(f"BURP  -  {PRESET_TITLE}", fontsize=14)

img = ax_spec.imshow(
    np.full((int(keep.sum()), n_frames), SPEC_DB_MIN, dtype=np.float32),
    aspect="auto", origin="lower", cmap="magma",
    vmin=SPEC_DB_MIN, vmax=SPEC_DB_MAX,
    extent=[-VIZ_SECONDS, 0, 0, FMAX])
ax_spec.set_xlabel("time (s), now = 0")
ax_spec.set_ylabel("frequency (Hz)")

colors = plt.cm.tab10(np.arange(len(PADS)))
bars = ax_pads.bar(range(len(PADS)), np.zeros(len(PADS)), color=colors)
ax_pads.set_ylim(0, 1)
ax_pads.set_xticks(range(len(PADS)))
ax_pads.set_xticklabels([f"Pad {i+1}: {p[0]}" for i, p in enumerate(PADS)], fontsize=9)
ax_pads.set_ylabel("layer level")

def update(_):
    if stop_event.is_set():
        plt.close(fig)
        return
    img.set_data(compute_spec(viz_buf.copy()))
    for bar, g in zip(bars, gains):
        bar.set_height(float(g))

fig.canvas.mpl_connect("close_event", lambda e: stop_event.set())
anim = FuncAnimation(fig, update, interval=UPDATE_MS, cache_frame_data=False)
fig.tight_layout(rect=[0, 0, 1, 0.95])

print("\nPlaying. Touch the pads! Close the window or press Enter here to stop.\n")
threading.Thread(target=wait_for_enter, daemon=True).start()

try:
    with sd.OutputStream(samplerate=SR, channels=1, blocksize=BLOCK,
                         device=OUTPUT_DEVICE, callback=callback):
        plt.show()
except KeyboardInterrupt:
    pass

stop_event.set()
print("\nStopped.")