# BURP: Button-controlled Unison Ratio Processor: Touch-Triggered Vocal Harmonizer with Just-Intonation Pitch Shifting

A touch-controlled harmony instrument. You record a vocal, the Python code renders pitch-shifted harmony layers using just-intonation ratios, and capacitive touch pads on an Arduino fade each layer in and out while the recording plays. A live spectrogram shows what is happening.

Built for PHY524 (Electronic Devices).

## How it works
1. Record a vocal take with the laptop microphone (or reuse a saved one).
2. Render one pitch-shifted copy per pad, with a light reverb. This happens offline, so there is no pitch-shifting latency.
3. Play the recording on a loop. The Arduino reads the pads and sends their states over USB serial. Touching a pad fades that layer in (about 50 ms), and releasing it fades the layer out.
4. A matplotlib window shows a scrolling spectrogram (4 s, 0-4 kHz) and a level bar for each pad.

Intervals are set in semitones converted from cents, e.g. 6:5 = 316 c = 3.16 semitones. Presets are in the `PRESETS` dictionary at the top of the script.

## Hardware
- Arduino Uno R3 (compatible board) with USB cable
- 4x TTP223 capacitive touch modules in momentary (non-latching) mode
- Breadboard and jumper wires
- Laptop with a microphone

Wiring: each module's VCC to the 5V rail and GND to the GND rail. The I/O pins go to Arduino pins 2, 3, 4 and 5 (pads 1 to 4).

## Setup
1. Upload `arduino/burp_touch/burp_touch.ino` with the Arduino IDE.
2. Close the IDE and the Serial Monitor so that Python can open the port.
3. Install the Python packages:
   `pip install -r requirements.txt`
4. Edit the settings at the top of `burp_demo_visual.py`: `PORT` (e.g. COM3) and `INPUT_DEVICE` (run `python -c "import sounddevice as sd; print(sd.query_devices())"` to find your microphone).
5. Run `python burp_demo_visual.py`.

## Limitations
- The harmony layers are fixed intervals above or below whatever is sung, so there is no key tracking. It sounds best over a held note or a slow melody.
- Large pitch shifts can sound unnatural on some voices, because the formants shift along with the pitch.
- Four of six planned pads are working. Visual feedback from the Arduino itself (LEDs or an OLED) is not implemented.
- Tested on Windows 11 with Python 3.11.