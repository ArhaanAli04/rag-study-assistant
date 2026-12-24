// A map's confidence arrives as a raw 0–100 float (46.282801862394514); show it as a whole percent.
export function formatConfidence(value) {
  const number = Number(value);
  if (value === null || value === undefined || Number.isNaN(number)) return "—";
  return `${Math.round(number)}%`;
}

// Day 26: the score's meaning changed. It is now how likely the searched documents hold the topic; a map
// built from the web only searched no documents and keeps a fixed value. Maps made before the change keep
// their old score (they are snapshots), so the tooltip is the only place the meaning is spelled out.
export const DOCUMENTS_CONFIDENCE_HINT = "How likely your documents hold this topic";
export const WEB_ONLY_CONFIDENCE_HINT = "Built from web sources only: no documents were searched, so this is a fixed value";

export function confidenceHint(sources) {
  return sources && Number(sources.documents) === 0 && Number(sources.web) > 0
    ? WEB_ONLY_CONFIDENCE_HINT
    : DOCUMENTS_CONFIDENCE_HINT;
}
