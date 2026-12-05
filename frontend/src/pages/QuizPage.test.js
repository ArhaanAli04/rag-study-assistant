// Day 20: a quiz from a project's files (or general knowledge). The page, its picker and the quiz
// display run together against a mocked fetch.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../contexts/AuthContext";
import QuizPage from "./QuizPage";

jest.mock("../components/TopNav", () => () => null);

const PROJECTS = [
  { id: 3, name: "Biology", archived: false },
  { id: 4, name: "Old course", archived: true },
];

const QUIZ_TEXT = "Question 1: What does chlorophyll absorb?\nA) Light\nB) Water\nC) Salt\nD) Soil\nCorrect Answer: A\nExplanation: It absorbs light.";

function respond(status, body) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
}

function mockFetch({ projects = () => respond(200, PROJECTS), quiz } = {}) {
  global.fetch = jest.fn((url, options = {}) => {
    const { pathname } = new URL(url);
    if (pathname === "/projects") return projects();
    if (pathname === "/quiz" && options.method === "POST") return quiz(JSON.parse(options.body));
    return respond(200, {});
  });
}

async function renderAt(url) {
  await act(async () => {
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={[url]}>
          <Routes>
            <Route path="/quiz" element={<QuizPage />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );
  });
}

async function generate(topic) {
  fireEvent.change(screen.getByPlaceholderText(/Machine Learning/), { target: { value: topic } });
  await act(async () => fireEvent.click(screen.getByRole("button", { name: /Generate Quiz/ })));
}

test("the picker offers General knowledge and the active projects only", async () => {
  mockFetch();
  await renderAt("/quiz");

  const picker = screen.getByLabelText("Questions from");
  expect(Array.from(picker.options).map((o) => o.textContent)).toEqual(["General knowledge", "Biology"]);
  expect(picker).toHaveValue("");
  expect(screen.getByText("Questions from general knowledge, not your files.")).toBeInTheDocument();
});

test("a project quiz sends project_id and shows the files and pages it used", async () => {
  const quiz = jest.fn(() => respond(200, {
    topic: "photosynthesis", difficulty: "medium", num_questions: 5, questions: QUIZ_TEXT, has_answers: true,
    project_id: 3, project_name: "Biology",
    sources: [{ file_name: "photosynthesis_basics.pdf", pages: [1, 2] }, { file_name: "notes.docx", pages: [] }],
  }));
  mockFetch({ quiz });
  await renderAt("/quiz");

  fireEvent.change(screen.getByLabelText("Questions from"), { target: { value: "3" } });
  expect(screen.getByText(/Questions only from the files in Biology/)).toBeInTheDocument();
  await generate("photosynthesis");

  expect(quiz).toHaveBeenCalledWith(expect.objectContaining({ topic: "photosynthesis", project_id: 3 }));
  const sources = screen.getByLabelText("Quiz sources");
  expect(sources).toHaveTextContent("Based on Biology:");
  expect(sources).toHaveTextContent("photosynthesis_basics.pdf (pp. 1, 2)");
  expect(sources).toHaveTextContent("notes.docx");
  // The parsed count, not the requested 5: a thin project may give fewer questions.
  expect(screen.getByText(/1 questions • medium difficulty/)).toBeInTheDocument();
});

test("a general quiz sends project_id null and shows no sources", async () => {
  const quiz = jest.fn(() => respond(200, {
    topic: "sorting", difficulty: "medium", num_questions: 5, questions: QUIZ_TEXT, has_answers: true,
    project_id: null, project_name: null, sources: [],
  }));
  mockFetch({ quiz });
  await renderAt("/quiz");

  await generate("sorting");

  expect(quiz).toHaveBeenCalledWith(expect.objectContaining({ project_id: null }));
  expect(screen.queryByLabelText("Quiz sources")).not.toBeInTheDocument();
});

test("the server's 422 explanation is shown as is", async () => {
  const detail = "Biology's files don't seem to cover 'French Revolution'. Try another topic, or use General knowledge.";
  mockFetch({ quiz: () => respond(422, { detail }) });
  await renderAt("/quiz?project=3");

  await generate("French Revolution");

  expect(screen.getByText(detail)).toBeInTheDocument();
});

test("?project= preselects an active project", async () => {
  mockFetch();
  await renderAt("/quiz?project=3");
  expect(screen.getByLabelText("Questions from")).toHaveValue("3");
});

test("an archived or unknown project in the link falls back to General knowledge with a note", async () => {
  mockFetch();
  await renderAt("/quiz?project=4");

  expect(screen.getByLabelText("Questions from")).toHaveValue("");
  expect(screen.getByText("That project isn't available, so this quiz will use General knowledge.")).toBeInTheDocument();
});

test("when the projects can't load, only General knowledge is offered", async () => {
  mockFetch({ projects: () => respond(500, { detail: "boom" }) });
  await renderAt("/quiz");

  expect(screen.getByLabelText("Questions from")).toBeDisabled();
  expect(screen.getByText("Couldn't load your projects, so only General knowledge is available.")).toBeInTheDocument();
});

test("with no projects, it links to the Projects page", async () => {
  mockFetch({ projects: () => respond(200, []) });
  await renderAt("/quiz");

  expect(screen.getByRole("link", { name: "Create a project" })).toHaveAttribute("href", "/projects");
});
