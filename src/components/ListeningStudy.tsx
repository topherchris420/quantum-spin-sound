import { paths, type StudyPath } from "@/lib/listening-study";

type Props = {
  active: StudyPath | null;
  starting: boolean;
  play: (path: StudyPath) => void;
  stop: () => void;
};

const studyNames: Record<StudyPath, string> = {
  "study-a": "A: Gurdjieff’s Enneagram",
  "study-b": "B: Doubling modulo 9",
};

function Orbit({ path }: { path: StudyPath }) {
  const order = paths[path];
  const coordinates = (n: number, radius = 62) => {
    const angle = 2 * Math.PI * n / 9;
    return [90 + radius * Math.sin(angle), 90 - radius * Math.cos(angle)];
  };
  const trajectory = [...order, order[0]].map(n => coordinates(n).join(",")).join(" ");
  const context = (path === "study-a" ? [9, 3, 6, 9] : [3, 6]).map(n => coordinates(n).join(",")).join(" ");
  return (
    <figure className="listening-orbit">
      <svg width="180" height="180" viewBox="0 0 180 180" aria-hidden="true" focusable="false">
        <circle cx="90" cy="90" r="62" fill="none" stroke="currentColor" opacity=".42" />
        <polyline points={context} fill="none" stroke="currentColor" opacity=".42" strokeDasharray="3 4" />
        <polyline points={trajectory} fill="none" stroke="currentColor" strokeWidth="3" strokeLinejoin="round" />
        {Array.from({ length: 9 }, (_, i) => {
          const n = i + 1;
          const [x, y] = coordinates(n);
          const [tx, ty] = coordinates(n, 78);
          return (
            <g key={n}>
              <circle cx={x} cy={y} r={order.includes(n) ? 4.5 : 2.5} fill="currentColor" opacity={order.includes(n) ? 1 : .45} />
              <text x={tx} y={ty} fill="currentColor" textAnchor="middle" dominantBaseline="central" fontSize="12">{n}</text>
            </g>
          );
        })}
      </svg>
      <figcaption><strong>{studyNames[path]}</strong><br />{order.join(" → ")}</figcaption>
    </figure>
  );
}

export function ListeningStudy({ active, starting, play, stop }: Props) {
  return (
    <section id="two-paths" className="listening-study glass-panel" aria-labelledby="two-paths-title">
      <p className="eyebrow">A Vers3Dynamics listening study</p>
      <h2 id="two-paths-title">Same six notes. Two paths.</h2>
      <p>Play both phrases before opening the diagrams. What changes when only the order changes?</p>
      <div className="listening-controls">
        <button type="button" onClick={() => play("study-a")} disabled={starting}>Play A</button>
        <button type="button" onClick={() => play("study-b")} disabled={starting}>Play B</button>
        <button type="button" onClick={stop} disabled={!starting && !active}>Stop study</button>
      </div>
      <p className="listening-status" role="status">{starting ? "Starting listening study…" : active ? `Playing phrase ${active === "study-a" ? "A" : "B"}` : "Ready to listen."}</p>
      <details>
        <summary>Reveal the diagrams</summary>
        <div className="listening-orbits"><Orbit path="study-a" /><Orbit path="study-b" /></div>
        <p>A uses the repeating decimal digits of 1/7. B repeatedly doubles, keeping the remainder after division by 9. Both play the same six pitches, with the same tone and timing. The dashed lines mark points outside these six-note paths. The pitch mapping is a creative choice, not a claim about universal tuning.</p>
        <p>
          <a href="https://gurdjieff.work/texts/isotm.pdf">Ouspensky’s account (chapter XIV)</a>
          {" · "}
          <a href="https://www.gurdjieff.justwizard.com/Enneagram.html">Dylan Stephens’s comparison</a>
          {" · "}
          <a href="https://huggingface.co/spaces/ciaochris/vers3dynamics-cymatics">Explore a different kind of pattern in Cymatics</a>
        </p>
      </details>
    </section>
  );
}
