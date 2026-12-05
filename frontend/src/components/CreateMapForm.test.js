const { fireEvent, render, screen, waitFor } = require("@testing-library/react");
const { MemoryRouter } = require("react-router-dom");
const CreateMapForm = require("./CreateMapForm").default;

const INDEXED = { id: 7, filename: "notes.pdf", chunks: 12 };
const NOT_SEARCHABLE = { id: 8, filename: "old-slides.pptx", chunks: 0 };

function respond(status, body) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
}

function mockApi({
  documents = () => respond(200, []), generate = () => respond(200, {}), projects = () => respond(200, []),
}) {
  global.fetch = jest.fn((url) => {
    if (url.endsWith("/documents")) return documents();
    if (url.endsWith("/projects")) return projects();
    if (url.endsWith("/api/concepts/generate")) return generate();
    return respond(404, {});
  });
}

function renderForm(props = {}) {
  return render(
    <MemoryRouter>
      <CreateMapForm onMapCreated={jest.fn()} onCancel={jest.fn()} {...props} />
    </MemoryRouter>
  );
}

function generateBody() {
  const call = global.fetch.mock.calls.find(([url]) => url.endsWith("/api/concepts/generate"));
  return call && JSON.parse(call[1].body);
}

function documentsCard() {
  return screen.getByRole("button", { name: /your documents/i });
}

async function submit(topic = "Photosynthesis") {
  fireEvent.change(screen.getByPlaceholderText(/neural networks/i), { target: { value: topic } });
  fireEvent.click(screen.getByRole("button", { name: /generate map/i }));
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("token", "jwt-for-demo");
});

test("with indexed documents the documents card is on by default and sent with the request", async () => {
  mockApi({ documents: () => respond(200, [INDEXED, NOT_SEARCHABLE]), generate: () => respond(200, { map_id: 1 }) });
  renderForm();
  expect(screen.getByText("Checking your documents…")).toBeInTheDocument();

  // Only the document with chunks counts.
  expect(await screen.findByText("Search your 1 indexed document")).toBeInTheDocument();
  expect(documentsCard()).toBeEnabled();
  expect(documentsCard()).toHaveAttribute("aria-pressed", "true");

  await submit();

  await waitFor(() => expect(global.fetch).toHaveBeenCalledWith(
    expect.stringMatching(/\/api\/concepts\/generate$/), expect.anything()
  ));
  const [, options] = global.fetch.mock.calls.find(([url]) => url.endsWith("/api/concepts/generate"));
  expect(JSON.parse(options.body)).toMatchObject({ topic: "Photosynthesis", use_documents: true, use_web: true });
});

test("without indexed documents the card is disabled and points to the Documents page", async () => {
  mockApi({ documents: () => respond(200, [NOT_SEARCHABLE]) });
  renderForm();

  expect(await screen.findByText("No indexed documents yet")).toBeInTheDocument();
  expect(documentsCard()).toBeDisabled();
  expect(documentsCard()).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByRole("link", { name: /upload a document first/i })).toHaveAttribute("href", "/documents");
});

test("if the documents can't be loaded the card says so and web search still works", async () => {
  mockApi({ documents: () => respond(500, { detail: "boom" }), generate: () => respond(200, { map_id: 1 }) });
  renderForm();

  expect(await screen.findByText("Couldn't load your documents")).toBeInTheDocument();
  expect(documentsCard()).toBeDisabled();

  await submit();
  await waitFor(() => {
    const call = global.fetch.mock.calls.find(([url]) => url.endsWith("/api/concepts/generate"));
    expect(JSON.parse(call[1].body)).toMatchObject({ use_documents: false, use_web: true });
  });
});

test.each([
  [422, "No passages in your documents match this topic. Try another topic or turn on web search."],
  [422, "Your documents don't seem to cover 'French Revolution'. Try another topic or turn on web search."],
  [502, "Couldn't build a concept map from the passages found. Try again or rephrase the topic."],
])("a %i from generate shows the server's message in the error box", async (status, detail) => {
  mockApi({ documents: () => respond(200, [INDEXED]), generate: () => respond(status, { detail }) });
  renderForm();
  await screen.findByText("Search your 1 indexed document");

  await submit();

  expect(await screen.findByRole("alert")).toHaveTextContent(detail);
});

// --- Day 20: "Search in" a project ---------------------------------------------------------------

const BIOLOGY = { id: 3, name: "Biology", archived: false };
const OLD = { id: 4, name: "Old course", archived: true };
const EMPTY_COURSE = { id: 5, name: "Empty course", archived: false };
const IN_BIOLOGY = [
  { id: 10, filename: "photosynthesis.pdf", chunks: 5, project_id: 3 },
  { id: 11, filename: "respiration.pdf", chunks: 4, project_id: 3 },
  { id: 12, filename: "chlorophyll_control.pdf", chunks: 3, project_id: null },
];

function scopePicker() {
  return screen.getByLabelText("Search in");
}

test("the picker offers all documents and the active projects, and counts each choice's files", async () => {
  mockApi({ documents: () => respond(200, IN_BIOLOGY), projects: () => respond(200, [BIOLOGY, OLD]) });
  renderForm();

  expect(await screen.findByText("Search your 3 indexed documents")).toBeInTheDocument();
  await waitFor(() => expect(scopePicker()).toBeEnabled());
  expect(Array.from(scopePicker().options).map((o) => o.textContent)).toEqual(["All my documents", "Biology"]);

  fireEvent.change(scopePicker(), { target: { value: "3" } });

  expect(screen.getByText("Search 2 indexed documents in Biology")).toBeInTheDocument();
  expect(screen.getByText("The map is kept in Biology and searches only its files.")).toBeInTheDocument();
});

test("a project map sends project_id; an all-documents map sends null", async () => {
  mockApi({
    documents: () => respond(200, IN_BIOLOGY), projects: () => respond(200, [BIOLOGY]),
    generate: () => respond(200, { map_id: 1 }),
  });
  renderForm();
  await waitFor(() => expect(scopePicker()).toBeEnabled());
  fireEvent.change(scopePicker(), { target: { value: "3" } });

  await submit();

  await waitFor(() => expect(generateBody()).toMatchObject({ project_id: 3, use_documents: true }));
});

test("without picking a project the map searches all documents", async () => {
  mockApi({
    documents: () => respond(200, IN_BIOLOGY), projects: () => respond(200, [BIOLOGY]),
    generate: () => respond(200, { map_id: 1 }),
  });
  renderForm();
  await screen.findByText("Search your 3 indexed documents");

  await submit();

  await waitFor(() => expect(generateBody()).toMatchObject({ project_id: null }));
});

test("a project without indexed files turns documents off and links to the project", async () => {
  mockApi({ documents: () => respond(200, IN_BIOLOGY), projects: () => respond(200, [BIOLOGY, EMPTY_COURSE]) });
  renderForm();
  await waitFor(() => expect(scopePicker()).toBeEnabled());

  fireEvent.change(scopePicker(), { target: { value: "5" } });

  expect(screen.getByText("No indexed documents in Empty course yet")).toBeInTheDocument();
  expect(documentsCard()).toBeDisabled();
  expect(documentsCard()).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByRole("link", { name: "Add files to Empty course" })).toHaveAttribute("href", "/projects/5");
});

test("a link's project is preselected; an archived one falls back to all documents with a note", async () => {
  mockApi({ documents: () => respond(200, IN_BIOLOGY), projects: () => respond(200, [BIOLOGY, OLD]) });
  const { unmount } = renderForm({ initialProjectId: 3 });
  await waitFor(() => expect(scopePicker()).toHaveValue("3"));
  expect(await screen.findByText("Search 2 indexed documents in Biology")).toBeInTheDocument();
  unmount();

  renderForm({ initialProjectId: 4 });
  expect(await screen.findByText(
    "That project isn't available for new maps, so this map will search all your documents."
  )).toBeInTheDocument();
  expect(scopePicker()).toHaveValue("");
});

test("if the projects can't load, maps search all documents", async () => {
  mockApi({ documents: () => respond(200, IN_BIOLOGY), projects: () => respond(500, { detail: "boom" }) });
  renderForm();

  expect(await screen.findByText("Couldn't load your projects, so this map will search all your documents.")).toBeInTheDocument();
  expect(scopePicker()).toBeDisabled();
});

test("an error page that isn't JSON gets a generic message", async () => {
  mockApi({
    documents: () => respond(200, [INDEXED]),
    generate: () => Promise.resolve({ ok: false, status: 500, json: () => Promise.reject(new SyntaxError("not JSON")) }),
  });
  renderForm();
  await screen.findByText("Search your 1 indexed document");

  await submit();

  expect(await screen.findByRole("alert")).toHaveTextContent("Failed to generate concept map");
});
