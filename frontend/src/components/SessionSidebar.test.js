// Day 20: the chat sidebar filters by project and searches titles, on the list it was given.
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import SessionSidebar, { filterSessions } from "./SessionSidebar";

const NOW = new Date().toISOString();
const SESSIONS = [
  { id: 1, title: "Chlorophyll in leaves", topic: "General", project_id: 3, project_name: "Biology", last_message_time: NOW },
  { id: 2, title: "Krebs cycle", topic: "General", project_id: 3, project_name: "Biology", last_message_time: NOW },
  { id: 3, title: "MapReduce basics", topic: "General", project_id: 7, project_name: "BDA", last_message_time: NOW },
  { id: 4, title: "Chlorophyll control", topic: "General", project_id: null, project_name: null, last_message_time: NOW },
];

function renderSidebar(sessions = SESSIONS) {
  render(
    <MemoryRouter>
      <SessionSidebar sessions={sessions} activeSessionId={null} onSelectSession={jest.fn()}
        onNewChat={jest.fn()} onDeleteSession={jest.fn()} />
    </MemoryRouter>
  );
}

function shownTitles() {
  return SESSIONS.map((s) => s.title).filter((title) => screen.queryByText(title));
}

function filter() {
  return screen.getByLabelText("Show chats from");
}

test("the filter offers all chats, no project and each project with chats, by name", () => {
  renderSidebar();

  expect(Array.from(filter().options).map((o) => o.textContent)).toEqual(["All chats", "No project", "BDA", "Biology"]);
  expect(shownTitles()).toHaveLength(4);
});

test("a project shows only its chats; No project only the unassigned ones", () => {
  renderSidebar();

  fireEvent.change(filter(), { target: { value: "p:3" } });
  expect(shownTitles()).toEqual(["Chlorophyll in leaves", "Krebs cycle"]);

  fireEvent.change(filter(), { target: { value: "none" } });
  expect(shownTitles()).toEqual(["Chlorophyll control"]);
});

test("the search matches titles, case-insensitively, inside the chosen project", () => {
  renderSidebar();

  fireEvent.change(screen.getByLabelText("Search chat titles"), { target: { value: "CHLORO" } });
  expect(shownTitles()).toEqual(["Chlorophyll in leaves", "Chlorophyll control"]);

  fireEvent.change(filter(), { target: { value: "p:3" } });
  expect(shownTitles()).toEqual(["Chlorophyll in leaves"]);
});

test("nothing matching says so, and Clear filters shows every chat again", () => {
  renderSidebar();

  fireEvent.change(screen.getByLabelText("Search chat titles"), { target: { value: "zzz" } });
  expect(screen.getByText("No chats match")).toBeInTheDocument();
  expect(shownTitles()).toEqual([]);

  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(shownTitles()).toHaveLength(4);
  expect(screen.getByLabelText("Search chat titles")).toHaveValue("");
});

test("with no chats at all there are no filters, only the empty state", () => {
  renderSidebar([]);

  expect(screen.getByText("No conversations yet")).toBeInTheDocument();
  expect(screen.queryByLabelText("Show chats from")).toBeNull();
});

test("filterSessions falls back to the session number for untitled chats", () => {
  const untitled = [{ id: 9, title: null, project_id: null }];
  expect(filterSessions(untitled, "all", "session 9")).toHaveLength(1);
  expect(filterSessions(untitled, "p:3", "")).toHaveLength(0);
});
