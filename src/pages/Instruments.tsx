import { useEffect } from "react";
import { Link } from "react-router-dom";
import { ThemeToggle } from "@/components/ThemeToggle";

const REPO = "https://github.com/topherchris420/quantum-spin-sound";

const layers = [
  ["01", "Live capture", "Movement and sound become two streams, sampled about 30 times a second into a rolling five-second window. Only numbers reach the analysis, never images or audio."],
  ["02", "Lead-lag engine", "Cross-correlation between the streams gives three numbers from 0 to 1, every 33 ms: sync, phase lag (which came first) and tension (fast jitter)."],
  ["03", "R.A.I.N. tribunal", "When tension crosses 0.75 or sync shifts by more than 0.40 within 3 s, James proposes a cause, Jasmine looks for noise, Luca reads the timing and Elena gives a verdict."],
  ["04", "Orpheus / ECHO", "The numbers drive a Chladni-style standing-wave plate and a quiet WebAudio drone whose pitch, stereo position and resonance follow them."],
];

function Code({ children, label }: { children: string; label: string }) {
  return (
    <pre className="instrument-code" aria-label={label} tabIndex={0}>
      <code>{children}</code>
    </pre>
  );
}

const Instruments = () => {
  useEffect(() => {
    const previous = document.title;
    document.title = "Local instruments · Vers3Dynamics Studio";
    window.scrollTo(0, 0);
    return () => {
      document.title = previous;
    };
  }, []);

  return (
    <div className="min-h-screen relative overflow-hidden noise-overlay">
      <div className="relative z-10 showcase-shell">
        <header className="showcase-nav">
          <Link to="/" className="brand-lockup" aria-label="Back to Vers3Dynamics Studio">
            <img src="/logo.jpg" alt="Vers3Dynamics mark" className="brand-image" />
            <div>
              <p className="nav-kicker">Quantum Spin Sound</p>
              <h1>Vers3Dynamics Studio</h1>
            </div>
          </Link>
          <nav className="nav-actions" aria-label="Site">
            <Link className="study-nav" to="/">Studio</Link>
            <a className="study-nav instruments-anchor" href="#eat-tribunal">E.A.T. Tribunal</a>
            <a className="study-nav instruments-anchor" href="#signal-room">Signal Room</a>
            <ThemeToggle />
          </nav>
        </header>

        <main className="showcase-main instruments-main">
          <section className="showcase-hero instruments-hero">
            <div className="hero-copy">
              <p className="eyebrow">Local instruments</p>
              <h2>Two instruments. Your own machine.</h2>
              <p className="hero-subcopy">
                In the spirit of Bell Labs’ Experiments in Art and Technology, the E.A.T. Cymatic Tribunal and
                Signal Room compare how you move with how you sound. Four R.A.I.N. Lab agents debate each shift,
                and a standing-wave plate and drone answer. Both run locally: camera and microphone data never
                leave your machine, and there is nothing to try on this page itself.
              </p>
              <div className="hero-metrics" aria-label="What the instruments share">
                <div>
                  <strong>04</strong>
                  <span>layers</span>
                </div>
                <div>
                  <strong>30</strong>
                  <span>Hz telemetry</span>
                </div>
                <div>
                  <strong>04</strong>
                  <span>agents</span>
                </div>
              </div>
            </div>
          </section>

          <section className="lab-deck instruments-layers" aria-label="The four layers">
            {layers.map(([number, title, body]) => (
              <article key={number} className="lab-card">
                <span>{number}</span>
                <h3>{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </section>

          <section id="eat-tribunal" className="listening-study glass-panel instrument-panel" aria-labelledby="eat-title">
            <p className="eyebrow">Instrument · Python 3.10 or newer</p>
            <h2 id="eat-title">E.A.T. Cymatic Tribunal</h2>
            <p>
              Python captures your webcam’s motion and your microphone’s energy and pitch, measures how they couple,
              and serves a WebGL Chladni plate, a drone and a telex log of the debates. If Python can’t open the camera
              or mic, the page captures them in the browser instead. With no hardware at all, a synthetic performer
              cycles through coupled, motion-leads, sound-leads, decoupled and jitter scenes.
            </p>
            <h3>Run it</h3>
            <Code label="Commands to run the E.A.T. Cymatic Tribunal">{`git clone ${REPO}
cd quantum-spin-sound/eat-tribunal
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
python server.py --open        # then press START on the page`}</Code>
            <p>
              Open <code>http://127.0.0.1:8000</code> if the page doesn’t open by itself, and use headphones so the
              drone stays out of the microphone. No camera? Run <code>python server.py --source synthetic</code>.
            </p>
            <h3>Optional: a local model for the debates</h3>
            <Code label="Commands to start Ollama">{`ollama serve          # skip if the Ollama app is already running
ollama pull llama3.2  # or: ollama pull mistral`}</Code>
            <p>Without Ollama, the tribunal still runs on built-in rules worked out from the numbers.</p>
            <p className="instrument-links">
              <a href={`${REPO}/tree/main/eat-tribunal`}>Source and full README</a>
            </p>
          </section>

          <section id="signal-room" className="listening-study glass-panel instrument-panel" aria-labelledby="signal-title">
            <p className="eyebrow">Instrument 01 · Python 3.12</p>
            <h2 id="signal-title">Signal Room</h2>
            <p>
              A localhost-only build where the browser reduces each camera frame and mic sample to numbers before
              anything reaches the server. Move a hand, make a sound, and compare the two traces. It can also take its
              motion stream from Wi-Fi instead of the camera.
            </p>
            <h3>Try it with nothing installed</h3>
            <p>
              In the <code>signal-room</code> folder of the repository, open <strong>Try Signal Room.html</strong> in your
              browser. It works offline and uses no camera, microphone, server or AI model.
            </p>
            <h3>Run it live</h3>
            <p>
              On Windows, double-click <strong>Start Signal Room.cmd</strong>, or run <code>py -3.12 launch.py</code>. On
              macOS or Linux:
            </p>
            <Code label="Commands to run Signal Room">{`git clone ${REPO}
cd quantum-spin-sound/signal-room
python3.12 launch.py`}</Code>
            <p>
              The launcher sets up its own environment on the first run (that step needs internet) and opens{" "}
              <code>http://127.0.0.1:8000/</code>. <strong>Run demo</strong> works without any permissions. Ollama is
              optional here too; without it the debate falls back to labeled rules.
            </p>

            <h3>Wi-Fi motion sensing</h3>
            <p>
              Signal Room can sense movement from how a body disturbs your own Wi-Fi, with no camera. Use it only in
              your own home, on your own network and equipment, and only where the people present know it’s running.
            </p>
            <ul className="instrument-list">
              <li>
                <strong>An ordinary laptop can’t capture Wi-Fi channel data.</strong> Standard drivers on Windows, macOS
                and most Linux machines don’t expose it.
              </li>
              <li>
                <strong>Laptop signal strength (Windows or Linux):</strong> set <code>SIGNAL_WIFI=rssi</code>. It is rough,
                and mostly notices someone walking between the laptop and the router.
              </li>
              <li>
                <strong>Real channel data:</strong> an ESP32 board running Espressif’s esp-csi or ESP32-CSI-Tool, plugged in
                by USB (<code>SIGNAL_WIFI=esp32-serial:COM4</code> on Windows), or a Raspberry Pi 3B+/4 with Nexmon CSI.
              </li>
              <li>
                <strong>No hardware:</strong> <code>SIGNAL_WIFI=synthetic</code> simulates a room where someone walks for
                7 seconds out of every 20.
              </li>
            </ul>
            <Code label="Starting Signal Room with Wi-Fi sensing in Windows PowerShell">{`$env:SIGNAL_WIFI = "rssi"      # or "esp32-serial:COM4", or "synthetic"
py -3.12 launch.py`}</Code>
            <p>
              Then press <strong>Start Wi-Fi + mic</strong>; only the microphone is requested. It detects movement, not
              presence: someone sitting still reads as still, and pets, fans and doors count as motion. It doesn’t
              identify, count or locate anyone, and it isn’t a security device.
            </p>
            <p className="instrument-links">
              <a href={`${REPO}/tree/main/signal-room`}>Source and full README</a>
            </p>
          </section>

          <section className="listening-study glass-panel instrument-panel" aria-labelledby="honest-title">
            <p className="eyebrow">Read the receipts carefully</p>
            <h2 id="honest-title">Evidence is not cause.</h2>
            <p>
              The agents’ receipts are hypotheses from local models or deterministic rules, not findings. Two streams
              moving together can share a cause without one driving the other, and timing includes sensor and browser
              delays. The plate is a simulation, not footage of a vibrating plate. Elena’s verdicts stay cautious for
              that reason.
            </p>
          </section>

          <footer className="showcase-footer">
            <span>Gesamtkunstwerk studio</span>
            <span>
              <Link className="study-nav" to="/">Back to the studio</Link>
            </span>
          </footer>
        </main>
      </div>
    </div>
  );
};

export default Instruments;
