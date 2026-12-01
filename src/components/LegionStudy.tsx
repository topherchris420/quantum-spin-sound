import { useState } from "react";
import {
  legionMidi, legionPaths, legionPhraseSeconds, legionSource, legionSpirits, SHUFFLE_SEED, type LegionPath,
} from "@/lib/legion-study";

type Label = "A" | "B";
type Props = {
  active: LegionPath | null;
  starting: boolean;
  play: (path: LegionPath) => void;
  stop: () => void;
};

const dataUrl = `https://github.com/${legionSource.repository}/blob/${legionSource.commit}/${legionSource.path}`;

// Bar heights follow the same scale as the pitches, so the picture is the melody.
function Contour({ path, title }: { path: LegionPath; title: string }) {
  const order = legionPaths[path];
  const counts = order.map(index => legionSpirits[index].legions);
  return (
    <figure className="legion-contour">
      <svg viewBox="0 0 360 84" preserveAspectRatio="none" aria-hidden="true" focusable="false">
        <line x1="0" x2="360" y1="83.5" y2="83.5" stroke="currentColor" opacity=".35" />
        {order.map((index, i) => {
          const height = 8 + (74 * (legionMidi(legionSpirits[index].legions) - 55)) / 24;
          return (
            <rect key={index} x={i * 5 + .5} y={84 - height} width="4" height={height}
              fill="currentColor" opacity={legionSpirits[index].legions === 200 ? 1 : .62} />
          );
        })}
      </svg>
      <figcaption><strong>{title}</strong><br />{counts.slice(0, 8).join(", ")} … {counts.at(-1)}</figcaption>
    </figure>
  );
}

export function LegionStudy({ active, starting, play, stop }: Props) {
  // Which button plays the book's order is decided once per visit, so the
  // question below can be answered by ear rather than by memory.
  const [bookLabel] = useState<Label>(() => (Math.random() < .5 ? "A" : "B"));
  const pathFor = (label: Label): LegionPath => (label === bookLabel ? "legions-book" : "legions-shuffled");
  const labelFor = (path: LegionPath): Label => (path === "legions-book" ? bookLabel : bookLabel === "A" ? "B" : "A");
  const seconds = Math.round(legionPhraseSeconds);

  return (
    <section id="seventy-two-counts" className="listening-study glass-panel" aria-labelledby="seventy-two-counts-title">
      <p className="eyebrow">A second listening study</p>
      <h2 id="seventy-two-counts-title">Seventy-two counts. Two orders.</h2>
      <p>
        The Goetia, the first book of the Lesser Key of Solomon, gives each of its seventy-two spirits a number of legions.
        One phrase plays those counts in the book's order. The other plays the same counts shuffled. Can you tell which is which?
      </p>
      <div className="listening-controls">
        <button type="button" onClick={() => play(pathFor("A"))} disabled={starting}>Play A</button>
        <button type="button" onClick={() => play(pathFor("B"))} disabled={starting}>Play B</button>
        <button type="button" onClick={stop} disabled={!starting && !active}>Stop study</button>
      </div>
      <p className="listening-status" role="status">
        {starting ? "Starting listening study…" : active ? `Playing phrase ${labelFor(active)}, about ${seconds} seconds` : `Ready to listen. Each phrase lasts about ${seconds} seconds.`}
      </p>
      <details>
        <summary>Reveal which is which</summary>
        <p><strong>This visit, phrase {bookLabel} was the book's order.</strong> The page picks at random each time it loads.</p>
        <div className="legion-contours">
          <Contour path="legions-book" title={`${bookLabel}: the book's order`} />
          <Contour path="legions-shuffled" title={`${bookLabel === "A" ? "B" : "A"}: shuffled`} />
        </div>
        <p>
          Each count sets one note: more legions, higher note, on a logarithmic scale that puts 6 legions at G3 and Paimon's 200 at G5,
          rounded to the nearest semitone. The tall bar is Paimon. Both phrases use exactly the same notes, tone and timing; only the order changes.
          The shuffle is fixed (seed {SHUFFLE_SEED}), so everyone hears the same one. The pitch mapping is a creative choice.
        </p>
        <p>
          Telling them apart, or not, is a result either way. Nothing here suggests the book orders its spirits to make a melody.
        </p>
        <p>
          <a href={dataUrl}>The counts, as checked in Vanta</a>
          {" · "}
          <a href={legionSource.scan}>The 1916 scan</a>
          {" · "}
          <a href="https://mitpress.vercel.app/seventy-two">Hear the seventy-two as an octave in Seventy-Two</a>
        </p>
      </details>
    </section>
  );
}
