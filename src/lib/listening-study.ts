export type StudyPath = "study-a" | "study-b";

function decimalDigitsOfOneSeventh() {
  let remainder = 1;
  return Array.from({ length: 6 }, () => {
    const dividend = remainder * 10;
    remainder = dividend % 7;
    return Math.floor(dividend / 7);
  });
}

function doublingOrbit() {
  let digit = 1;
  return Array.from({ length: 6 }, () => {
    const next = digit;
    digit = digit * 2 % 9;
    return next;
  });
}

export const paths = {
  "study-a": decimalDigitsOfOneSeventh(),
  "study-b": doublingOrbit(),
} as const;

const pitchByDigit: Readonly<Record<number, number>> = { 1: 62, 2: 65, 4: 67, 5: 69, 7: 72, 8: 74 };
export const studyStep = 0.55;
export const studyNoteLength = 0.47;

export function studyNotes(path: StudyPath) {
  return paths[path].map((digit, i) => ({
    frequency: 440 * 2 ** ((pitchByDigit[digit] - 69) / 12),
    offset: i * studyStep,
    duration: studyNoteLength,
  }));
}
