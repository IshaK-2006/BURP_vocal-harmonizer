import time
import threading
import numpy as np
import serial
import sounddevice as sd
import soundfile as sf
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
PADS = PRESETS[input("Preset number: ").strip() or "1"][1]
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

    outdata[:, 0] = np.clip(mix * valid, -1.0, 1.0)

print("\nPlaying. Touch the pads! Press Enter to stop.\n")
threading.Thread(target=wait_for_enter, daemon=True).start()

try:
    with sd.OutputStream(samplerate=SR, channels=1, blocksize=BLOCK,
                         device=OUTPUT_DEVICE, callback=callback):
        while not stop_event.is_set():
            active = [PADS[i][0] for i in range(len(PADS)) if targets[i] > 0.5]
            print("\rActive: " + (", ".join(active) if active else "none (dry only)") + " " * 30,
                  end="", flush=True)
            time.sleep(0.1)
except KeyboardInterrupt:
    pass

stop_event.set()
print("\nStopped.")