import { render, screen } from "@testing-library/react";
import MapListView from "./MapListView";
import {
  DOCUMENTS_CONFIDENCE_HINT,
  WEB_ONLY_CONFIDENCE_HINT,
  confidenceHint,
  formatConfidence,
} from "../utils/formatConfidence";

const MAP = {
  id: 1,
  topic: "Photosynthesis",
  created_at: "2026-11-15T12:00:00",
  node_count: 12,
  edge_count: 11,
  sources: { documents: 4, web: 0 },
  confidence: 46.282801862394514, // what the Day 17 live check showed unrounded
};

test("a map card shows its confidence as a whole percent", () => {
  render(<MapListView maps={[MAP]} loading={false} onViewMap={() => {}} onDeleteMap={() => {}} />);

  expect(screen.getByText("46% confident")).toBeInTheDocument();
  expect(screen.queryByText(/46\.28/)).toBeNull();
});

test("the confidence badge explains what the score means (Day 26)", () => {
  const webOnly = { ...MAP, id: 3, topic: "Volcanoes", sources: { documents: 0, web: 6 }, confidence: 70 };
  render(<MapListView maps={[MAP, webOnly]} loading={false} onViewMap={() => {}} onDeleteMap={() => {}} />);

  expect(screen.getByText("46% confident")).toHaveAttribute("title", DOCUMENTS_CONFIDENCE_HINT);
  expect(screen.getByText("70% confident")).toHaveAttribute("title", WEB_ONLY_CONFIDENCE_HINT);
});

test.each([
  [{ documents: 4, web: 0 }, DOCUMENTS_CONFIDENCE_HINT],
  [{ documents: 2, web: 3 }, DOCUMENTS_CONFIDENCE_HINT],
  [{ documents: 0, web: 5 }, WEB_ONLY_CONFIDENCE_HINT],
  [undefined, DOCUMENTS_CONFIDENCE_HINT],
])("confidenceHint(%p)", (sources, expected) => {
  expect(confidenceHint(sources)).toBe(expected);
});

test("a map built in a project shows the project's badge; one in no project shows none", () => {
  render(
    <MapListView
      maps={[{ ...MAP, id: 2, topic: "Respiration", project_id: 3, project_name: "Biology" }, MAP]}
      loading={false} onViewMap={() => {}} onDeleteMap={() => {}}
    />
  );

  expect(screen.getAllByText(/📁/)).toHaveLength(1);
  expect(screen.getByText("📁 Biology")).toBeInTheDocument();
});

test.each([
  [46.282801862394514, "46%"],
  [46.5, "47%"],
  [0, "0%"],
  [100, "100%"],
  ["70.4", "70%"],
  [null, "—"],
  [undefined, "—"],
  ["n/a", "—"],
])("formatConfidence(%p) is %p", (value, expected) => {
  expect(formatConfidence(value)).toBe(expected);
});
