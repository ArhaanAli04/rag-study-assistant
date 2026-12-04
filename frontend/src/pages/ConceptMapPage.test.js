// Day 20: links from a project's page. ?map=<id> opens that map in the viewer; ?project=<id> opens the
// create form preselected to the project. The form and viewer are stubbed: these tests are about
// what the URL opens.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider } from "../contexts/AuthContext";
import ConceptMapPage from "./ConceptMapPage";

jest.mock("../components/TopNav", () => () => null);
jest.mock("../components/CreateMapForm", () => (props) => (
  <div data-testid="create-form" data-project={String(props.initialProjectId)} />
));
jest.mock("../components/ConceptMapViewer", () => (props) => (
  <div data-testid="viewer">
    {props.mapData.topic}
    <button onClick={props.onBack}>back</button>
  </div>
));

const MAP = { id: 21, topic: "Photosynthesis", nodes: [], edges: [], project_id: 3, project_name: "Biology" };

function respond(status, body) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
}

function CurrentUrl() {
  const location = useLocation();
  return <output data-testid="url">{location.pathname + location.search}</output>;
}

async function renderAt(url, { map = () => respond(200, MAP) } = {}) {
  global.fetch = jest.fn((requestUrl) => {
    const { pathname } = new URL(requestUrl);
    if (pathname === "/api/concepts/maps/21") return map();
    return respond(200, { maps: [], total: 0 });
  });
  await act(async () => {
    render(
      <AuthProvider>
        <MemoryRouter initialEntries={[url]}>
          <Routes>
            <Route path="/concept-maps" element={<><ConceptMapPage /><CurrentUrl /></>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    );
  });
}

test("?map= opens that map in the viewer, and Back returns to the list", async () => {
  await renderAt("/concept-maps?map=21");

  expect(screen.getByTestId("viewer")).toHaveTextContent("Photosynthesis");
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "back" })));
  expect(screen.queryByTestId("viewer")).toBeNull();
  expect(screen.getByTestId("url")).toHaveTextContent(/^\/concept-maps$/);
});

test("a ?map= that isn't the user's (404) shows an error on the list", async () => {
  await renderAt("/concept-maps?map=21", { map: () => respond(404, { detail: "Concept map not found" }) });

  expect(screen.queryByTestId("viewer")).toBeNull();
  expect(screen.getByText(/That concept map was not found\./)).toBeInTheDocument();
});

test("?project= opens the create form preselected to that project", async () => {
  await renderAt("/concept-maps?project=3");

  expect(screen.getByTestId("create-form")).toHaveAttribute("data-project", "3");
});

test("a plain /concept-maps opens the list with no project", async () => {
  await renderAt("/concept-maps");

  expect(screen.queryByTestId("create-form")).toBeNull();
  expect(screen.queryByTestId("viewer")).toBeNull();
});
