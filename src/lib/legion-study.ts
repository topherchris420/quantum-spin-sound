// The Goetia gives each of its seventy-two spirits a number of legions. One
// phrase plays those counts in the book's order; the other plays the same
// counts shuffled once with a fixed seed. Notes, tone and timing are shared,
// so the order is the only difference between them.

export type LegionPath = "legions-book" | "legions-shuffled";

// Copied from Vanta's checked dataset; see its docs/goetia.md for how each
// count was read from the scan.
export const legionSource = {
  repository: "topherchris420/vanta",
  commit: "b6710116c7ca62cad4f8ef5d2242c6caf81e7676",
  path: "data/goetia/spirits.json",
  sha256: "426916d7b206a97927835243cf8677968a4f3e257727735f9bd908cfd8dd86f9",
  scan: "https://archive.org/details/lesserkeyofsolom00dela",
  pages: "book pp. 22–45",
} as const;

const NAMES = [
  "Bael", "Agares", "Vassago", "Samigina", "Marbas", "Valefor", "Amon", "Barbatos", "Paimon", "Buer",
  "Gusion", "Sitri", "Beleth", "Lerajé", "Eligos", "Zepar", "Botis", "Bathim", "Sallos", "Purson",
  "Marax", "Ipos", "Aim", "Naberius", "Glasya-Labolas", "Buné", "Ronové", "Berith", "Astaroth", "Forneus",
  "Foras", "Asmoday", "Gäap", "Furfur", "Marchosias", "Stolas", "Phenex", "Halphas", "Malphas", "Räum",
  "Focalor", "Vepar", "Sabnock", "Shax", "Viné", "Bifrons", "Vual", "Häagenti", "Crocell", "Furcas",
  "Balam", "Alloces", "Caïm", "Murmur", "Orobas", "Gremory", "Ose", "Amy", "Orias", "Vapula",
  "Zagan", "Valac", "Andras", "Haures", "Andrealphus", "Cimeies", "Amdusias", "Belial", "Decarabia", "Seere",
  "Dantalion", "Andromalius",
] as const;

const LEGIONS = [
  66, 31, 26, 30, 36, 10, 40, 30, 200, 50, 40, 60, 85, 30, 60, 26, 60, 30, 30, 22,
  30, 36, 26, 19, 36, 30, 19, 26, 40, 29, 29, 72, 66, 26, 30, 26, 20, 26, 40, 30,
  30, 29, 50, 30, 36, 6, 37, 33, 48, 20, 40, 36, 30, 30, 20, 26, 30, 36, 30, 36,
  33, 38, 30, 36, 30, 20, 29, 50, 30, 26, 36, 36,
] as const;

export const legionSpirits = NAMES.map((name, i) => ({ n: i + 1, name, legions: LEGIONS[i] }));

// 1916, the year of the printing the counts were read from. Fixed, so every
// visitor hears the same shuffle.
export const SHUFFLE_SEED = 1916;

function mulberry32(seed: number) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Fisher–Yates over spirit indices.
export function shuffledOrder(seed = SHUFFLE_SEED): number[] {
  const random = mulberry32(seed);
  const order = LEGIONS.map((_, i) => i);
  for (let i = order.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

export const legionPaths: Readonly<Record<LegionPath, readonly number[]>> = {
  "legions-book": LEGIONS.map((_, i) => i),
  "legions-shuffled": shuffledOrder(),
};

const FEWEST = Math.min(...LEGIONS);
const MOST = Math.max(...LEGIONS);

// Larger counts sound higher: a logarithmic scale over two octaves, 6 legions
// at G3 and 200 at G5, rounded to the nearest semitone. A creative mapping.
export function legionMidi(count: number) {
  return 55 + Math.round((24 * Math.log(count / FEWEST)) / Math.log(MOST / FEWEST));
}

export const legionStep = 0.2;
export const legionNoteLength = 0.17;

export function legionNotes(path: LegionPath) {
  return legionPaths[path].map((index, i) => ({
    index,
    frequency: 440 * 2 ** ((legionMidi(LEGIONS[index]) - 69) / 12),
    offset: i * legionStep,
    duration: legionNoteLength,
  }));
}

export const legionPhraseSeconds = LEGIONS.length * legionStep;
