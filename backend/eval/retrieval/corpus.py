"""The eval corpus: files in backend/eval/corpus/ (gitignored), pinned by a committed manifest.json.

The files are indexed through the app's own IndexingService into document_chunks, under one eval
user that every run deletes and re-creates (Day 15: retrieval runs in Postgres), so the chunks are
exactly what an upload would produce. The database is EVAL_DATABASE_URL's (eval/retrieval/database.py),
or the one a test passes in.
"""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.models import Chunk, Document, Project, User
from app.db.scope import DocumentScope
from app.retrieval.embeddings import EmbeddingService
from app.services.indexing_service import IndexingService
from eval.retrieval.metrics import PageKey

CORPUS_DIR = Path(__file__).resolve().parent.parent / "corpus"
MANIFEST_NAME = "manifest.json"
SUPPORTED_SUFFIXES = (".pdf", ".pptx")
# .invalid is a reserved TLD: this account can never belong to a real person.
EVAL_USER_EMAIL = "retrieval-eval@eval.invalid"
# Day 26 (golden set, the "one small document" case from Day 16): this file is put in an eval project, so
# golden items with scope "single_doc" search it alone. Scope "all" still searches every file, so the
# retrieval and generation evals see exactly the corpus they did before.
SINGLE_DOC_FILE = "test_doc1.pdf"
SINGLE_DOC_PROJECT = "eval-single-doc"


class CorpusError(RuntimeError):
    pass


@dataclass(frozen=True)
class CorpusFile:
    document_id: int
    file_name: str
    sha256: str


@dataclass
class IndexedCorpus:
    files: List[CorpusFile]
    embedding_service: EmbeddingService
    session_factory: sessionmaker
    # A string, like every user id retrieval sees (CLAUDE.md: index metadata keeps string ids).
    user_id: str
    chunk_counts: Dict[str, int]
    # The eval project holding SINGLE_DOC_FILE; None when the corpus doesn't contain that file.
    single_doc_project_id: Optional[int] = None

    def scope(self, name: str) -> DocumentScope:
        """A golden item's scope by name: "all" or "single_doc"."""
        if name == "all":
            return DocumentScope.all()
        if name == "single_doc":
            if self.single_doc_project_id is None:
                raise CorpusError(f"scope single_doc needs {SINGLE_DOC_FILE} in the corpus")
            return DocumentScope.project(self.single_doc_project_id)
        raise CorpusError(f"unknown scope {name!r}")

    @property
    def chunks(self) -> List[Dict[str, Any]]:
        """Chunk text, file_name and page_num in indexing order."""
        with self.session_factory() as db:
            rows = db.execute(
                select(Chunk.text, Document.file_name, Chunk.page)
                .join(Document, Document.id == Chunk.document_id)
                .where(Chunk.user_id == int(self.user_id))
                .order_by(Chunk.id)
            )
            return [{"text": text, "file_name": file_name, "page_num": page} for text, file_name, page in rows]

    def page_texts(self) -> Dict[PageKey, str]:
        pages: Dict[PageKey, List[str]] = {}
        for chunk in self.chunks:
            pages.setdefault((chunk["file_name"], chunk["page_num"]), []).append(chunk["text"])
        return {key: "\n".join(texts) for key, texts in pages.items()}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(corpus_dir: Path = CORPUS_DIR) -> List[CorpusFile]:
    paths = sorted(p for p in corpus_dir.iterdir() if p.suffix.lower() in SUPPORTED_SUFFIXES)
    if not paths:
        raise CorpusError(f"no .pdf / .pptx files in {corpus_dir}")
    files = [CorpusFile(i, p.name, sha256_of(p)) for i, p in enumerate(paths, start=1)]
    manifest = {"files": [{"document_id": f.document_id, "file_name": f.file_name, "sha256": f.sha256} for f in files]}
    (corpus_dir / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return files


def load_manifest(corpus_dir: Path = CORPUS_DIR) -> List[CorpusFile]:
    manifest_path = corpus_dir / MANIFEST_NAME
    if not manifest_path.exists():
        raise CorpusError(f"{manifest_path} is missing; create it with python -m eval.retrieval.corpus")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    return [CorpusFile(int(f["document_id"]), str(f["file_name"]), str(f["sha256"])) for f in raw["files"]]


def verify_corpus(files: List[CorpusFile], corpus_dir: Path = CORPUS_DIR) -> None:
    """Results name the manifest, so a file that changed since would make them lie."""
    problems = []
    for f in files:
        path = corpus_dir / f.file_name
        if not path.exists():
            problems.append(f"missing: {f.file_name}")
        elif sha256_of(path) != f.sha256:
            problems.append(f"changed since the manifest was written: {f.file_name}")
    if problems:
        raise CorpusError("; ".join(problems))


def index_corpus(
    embedding_service: EmbeddingService,
    corpus_dir: Path = CORPUS_DIR,
    session_factory: sessionmaker | None = None,
    single_doc_file: str = SINGLE_DOC_FILE,
    user_email: str = EVAL_USER_EMAIL,
) -> IndexedCorpus:
    files = load_manifest(corpus_dir)
    verify_corpus(files, corpus_dir)
    if session_factory is None:
        from eval.retrieval.database import eval_session_factory

        session_factory = eval_session_factory()
    indexing = IndexingService(embedding_service)

    with session_factory() as db:
        # ON DELETE CASCADE takes the previous run's documents and chunks with the user.
        db.query(User).filter(User.email == user_email).delete(synchronize_session=False)
        user = User(email=user_email)
        db.add(user)
        db.flush()
        eval_user_id = user.id
        # index_document refuses uncommitted writes (it ends the read transaction before embedding,
        # v0.3.1), so the user and each document row are committed before their chunks. A run that
        # stops halfway leaves a partial eval user, which the next run deletes first.
        single_doc_project_id: Optional[int] = None
        if any(f.file_name == single_doc_file for f in files):
            project = Project(user_id=eval_user_id, name=SINGLE_DOC_PROJECT)
            db.add(project)
            db.flush()
            single_doc_project_id = project.id
        db.commit()
        chunk_counts: Dict[str, int] = {}
        for f in files:
            path = corpus_dir / f.file_name
            document = Document(
                user_id=eval_user_id, file_name=f.file_name, file_path=str(path), file_hash=f.sha256,
                version=1, is_active=True,
                project_id=single_doc_project_id if f.file_name == single_doc_file else None,
            )
            db.add(document)
            db.flush()
            document_id = document.id
            db.commit()
            result = indexing.index_document(
                db, file_path=str(path), user_id=eval_user_id, document_id=document_id,
                document_version=1, file_name=f.file_name,
            )
            db.commit()
            chunk_counts[f.file_name] = result.chunks_indexed
        user_id = str(eval_user_id)

    return IndexedCorpus(files, embedding_service, session_factory, user_id, chunk_counts, single_doc_project_id)


def indexed_page_texts(session_factory: sessionmaker) -> Dict[PageKey, str]:
    """The page texts of the corpus as the last eval run indexed it, without re-indexing (no embedder,
    no key): for checking a dataset against the corpus, and for the golden review sheet."""
    with session_factory() as db:
        user_id = db.execute(select(User.id).where(User.email == EVAL_USER_EMAIL)).scalar_one_or_none()
        if user_id is None:
            raise CorpusError("the eval database holds no indexed corpus yet; run any eval once first")
        rows = db.execute(
            select(Chunk.text, Document.file_name, Chunk.page)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.user_id == user_id)
            .order_by(Chunk.id)
        ).all()
    pages: Dict[PageKey, List[str]] = {}
    for text, file_name, page in rows:
        pages.setdefault((file_name, page), []).append(text)
    return {key: "\n".join(texts) for key, texts in pages.items()}


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for written in write_manifest():
        logging.getLogger("eval.corpus").info("%d  %s  %s", written.document_id, written.sha256[:12], written.file_name)
