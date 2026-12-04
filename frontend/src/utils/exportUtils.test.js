// Day 20: an exported chat says which project's files it answered from.
import { chatMarkdown, projectLine } from "./exportUtils";

// jsPDF isn't needed for the Markdown text (and its canvas parts don't run in jsdom).
jest.mock("jspdf", () => jest.fn());
jest.mock("jspdf-autotable", () => ({}));

const MESSAGES = [
  { role: "user", content: "What does chlorophyll do?", sources: [] },
  { role: "assistant", content: "It absorbs light.", sources: ["photosynthesis_basics.pdf (p. 1)"] },
];

test("a project chat's Markdown names its project under the title", () => {
  const markdown = chatMarkdown(MESSAGES, "Chlorophyll", "Biology");

  expect(markdown.startsWith("# Chlorophyll\n\n**Project: Biology**\n\n")).toBe(true);
  expect(markdown).toContain("It absorbs light.");
  expect(markdown).toContain("1. photosynthesis_basics.pdf (p. 1)");
});

test("a chat in no project says so", () => {
  expect(chatMarkdown(MESSAGES, "Misc", null)).toContain("**Project: none**");
  expect(projectLine(undefined)).toBe("Project: none");
});
