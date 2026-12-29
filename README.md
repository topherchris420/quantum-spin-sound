<div align="center">

<img src="public/logo.jpg" width="150" alt="Vers3Dynamics Studio logo" />

# Vers3Dynamics Studio

**Drag the virtual record and hear the notes bend.**

This experimental browser instrument from [Vers3Dynamics](https://vers3dynamics.com/) pairs a digital vinyl deck with a Web Audio synthesizer. As your gesture changes the pitch and filter, follow the sound in the waveform, spectrogram, and animated field.

**[Enter the studio →](https://bell-labs.vercel.app/)** · [Try the listening study](https://bell-labs.vercel.app/#two-paths) · [Get it running locally](#run-locally) · [What actually works](#what-actually-works) · [Inside the instrument](#inside-the-instrument) · [Known gaps](#known-gaps)

</div>

<sub>Studio logo, not a screenshot of the interactive experience.</sub>

**More to explore:** [Cymatic Tribunal](eat-tribunal/README.md) · [Signal Room](signal-room/README.md) · [Wi-Fi sensor check](wifi-sensor-check/README.md)

## Try it in one minute

1. **Open the [studio](https://bell-labs.vercel.app/).** Nothing plays on arrival. Press Play or lower the needle to start the built-in sound.
2. **Play the instrument.** The current playback creates a built-in layered synthesizer arrangement using the Web Audio API.
3. **Touch the vinyl.** Moving the record while it is playing bends pitch, shifts filtering and changes volume. Surface noise responds to scratching. Pause stops the sound; Reset score restores only the sample text.
4. **Watch the sound.** The waveform, spectrum and animated field respond to the audio signal.
5. **Change the view.** Explore the display, layout and theme; turn down the volume before experimenting with scratch gestures.

No account or AI model is required. As with other Web Audio experiences, playback depends on browser audio permissions and user interaction.

## Same six notes, two paths

In the [listening study](https://bell-labs.vercel.app/#two-paths), play A and B before opening the diagrams. One phrase follows the repeating decimal digits of 1/7; the other follows doubling modulo 9. The notes, tone and timing stay fixed, so the only musical change is the order. This is a sonification, not a model of a physical vortex or a claim about universal tuning. The diagrams work without sound.

## Seventy-two counts, two orders

A [second study](https://bell-labs.vercel.app/#seventy-two-counts) plays the legion counts that the *Goetia* gives its seventy-two spirits, one note per spirit, from 6 legions at G3 to Paimon's 200 at G5. One phrase keeps the book's order; the other plays the same counts shuffled once with a fixed seed (1916), which leaves only Forneus in place. Which button plays which is decided at random on each visit, and the answer sits behind a reveal. The counts are copied from [Vanta's checked dataset](https://github.com/topherchris420/vanta/blob/b6710116c7ca62cad4f8ef5d2242c6caf81e7676/data/goetia/spirits.json), read from the 1916 printing, and the [tests](tests/legion-study.test.js) pin them. The pitch mapping is a creative choice; telling the phrases apart, or failing to, is a result either way, and nothing here claims the book orders its spirits as a melody.

## When two signals only look in sync

The browser studio above is a musical instrument. The [Cymatic Tribunal](eat-tribunal/README.md) is a separate local experiment with motion, sound and a reactive plate. Start with generated inputs: **no camera, microphone or model required**.

In [600 simulated pairs of unrelated, slowly changing signals](eat-tribunal/bench/RESULTS.md#1-false-synchronization-unrelated-pairs-one-5-s-window-600-pairs-each), the share of five-second windows scoring at least 0.30 fell from 88% to 1% for the AR(1) 0.9 condition. The trade-off: weaker planted coupling can also score lower. These are synthetic benchmarks, not measurements from a room. The separate [Signal Room](signal-room/README.md) has its own engine, and a [replay of real Wi-Fi recordings](signal-room/README.md#watch-wi-fi-notice-someone-walking) with its hits and misses.

[![Signal Room replay of a real recording: ground truth says Walking, the detector says Still, and the caption reads Missed it.](signal-room/real-recording-preview.png)](signal-room/README.md#watch-wi-fi-notice-someone-walking)

*One missed interval from Signal Room’s separate recorded Wi-Fi replay, not a screenshot of the browser synthesizer. [Open the replay, full limitations and recording-source credits](signal-room/README.md#watch-wi-fi-notice-someone-walking). Signal Room has not been tested on hardware of our own.*

## What actually works

| Part | Current implementation | Evidence in the code |
| --- | --- | --- |
| Virtual vinyl | Drag interaction with signed scratch velocity; pitch, filter and gain respond in the running audio graph | [VinylPlayer](src/components/VinylPlayer.tsx) · [audio graph](src/pages/Index.tsx) |
| Sound engine | Layered bass, arpeggio, pad, modulation, delay, crackle and surface noise synthesized in browser | [Index](src/pages/Index.tsx) |
| Visualization | Frequency bars, time-domain waveform, spectrogram, animated visual effects | [AudioVisualizer](src/components/AudioVisualizer.tsx) · [EnhancedVisualizer](src/components/EnhancedVisualizer.tsx) |
| Code panel | Editable, syntax-highlighted sample patterns | [CodeEditor](src/components/CodeEditor.tsx) |
| Experience | Theme controls, fullscreen presentation and a discoverable audio interaction | [Studio page](src/pages/Index.tsx) |

**Important distinction:** the editor displays and allows changes to Strudel-like pattern text, but the current Play handler **does not evaluate that text**. It constructs its own fixed Web Audio oscillator arrangement. This is an interactive synthesizer and visual experience today, **not yet a working arbitrary-pattern Strudel live-coding environment**. The dependencies and editor are present, but connecting the language to the sound engine is still future implementation work.

### A mathematical question worth testing

**Does changing a displayed music pattern change the measured output spectrum as predicted?** The [proposed study](docs/MATH_RESEARCH.md) names assumptions, an existing baseline and a negative control. Candidate mathematics can be explored through [R.A.I.N.'s shared reference scout](https://github.com/topherchris420/lop-nur-twin/blob/main/docs/MATH_PORTFOLIO.md). **No additional mathematical capability has been demonstrated here yet.**

## Inside the instrument

```text
gesture on record ──► scratch velocity ──► pitch / filter / level
                                               │
built-in Web Audio voices ──► audio graph ──────┼──► speakers
                                               │
                                               └──► analyser
                                                       ├── waveform
                                                       ├── spectrum
                                                       └── reactive geometry

editable pattern panel ──► UI state (not yet audio evaluation)
```

The current visual language is *quantum-inspired*: waveforms, orbital motion and geometric fields are artistic representations, **not quantum-computing simulations or measurements**. Meyda is included for audio analysis; the playing instrument is built on the browser's audio graph rather than external physiological signals.

## Run locally

Requirements: a recent Node.js LTS release and npm.

```bash
git clone https://github.com/topherchris420/quantum-spin-sound.git
cd quantum-spin-sound
npm install
npm run dev
```

Open the local URL printed by Vite.

```bash
node --test tests/*.test.js
npm run lint
npm run build
npm run preview
```

The repository has Vite, React, TypeScript, CodeMirror, Three.js, Framer Motion, Meyda and Web Audio. The layout tests run with `node --test tests/*.test.js` and do not require an audio device. A passing build does not prove audio compatibility in every browser.

## Known gaps

- **The code editor is not connected to playback.** The first substantive audio feature to implement is a true, evaluated pattern engine with lifecycle control, error feedback and safe stopping behavior.
- **Audio needs hands-on testing.** Automated build/lint checks cannot establish crackle levels, scratch ergonomics or accessibility across speakers, browsers and devices.
- **No biosignal input or validated human-state adaptation.** This is an audiovisual instrument, not a measurement device or a clinical intervention.
- **No committed demo screenshot or runtime GIF of the browser studio yet.** The logo above is an existing repository asset, not a depiction of the running interface. The separate Signal Room replay still is identified above.

## Where to build next

The clearest next experiment is small enough to falsify: edit one note in the pattern panel, press Play and verify whether the produced pitch changes. Today it does not. Connecting a documented Strudel evaluation path to actual note scheduling would make that test pass and move the experience from *sound with visible code* to *sound controlled by code*.

After that: a session export, reproducible sound-state capture, and optional documented control inputs. Keep the audio experience useful before claiming adaptation.

## Contribute

The [source](src/) is open for inspection. If you improve the audio engine, share a before/after recording, browser, reproduction steps and a description of how the code reaches the speaker. [Open an issue](https://github.com/topherchris420/quantum-spin-sound/issues) or propose a pull request.

## Credits and usage

Created within [Vers3Dynamics](https://vers3dynamics.com/). Built with browser-native Web Audio, [Strudel](https://strudel.cc/) ecosystem packages, [CodeMirror](https://codemirror.net/), [Meyda](https://meyda.js.org/) and [Lovable](https://lovable.dev/).

**License note:** the repository currently has no committed `LICENSE` file. A dependency's license does not automatically license the project's own source. Check with the author before reuse beyond what applicable law permits.

*Resonance as substrate. Intelligence as a layer. Here, the instrument is sound.*
