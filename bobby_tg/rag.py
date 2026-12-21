"""Модуль RAG: база знаний в ChromaDB — индексация файлов из data/ и поиск по ним.

Поддерживаемые форматы: .txt, .md, .pdf (через pypdf), .docx (через python-docx).

Векторы считаются ЛОКАЛЬНО (TF-IDF со словарём корпуса), поэтому индексация и поиск
не зависят от внешних API и не требуют доступности GigaChat. Словарь и веса IDF
сохраняются в rag_store/vectorizer.json, чтобы запросы после перезапуска бота
считались в той же размерности, что и проиндексированные фрагменты.
"""

import json
import logging
import math
import re
import uuid
from pathlib import Path

try:
    import chromadb
except ImportError:  # pragma: no cover
    chromadb = None

logger = logging.getLogger("bot.rag")

DATA_DIR = Path("data")
DB_DIR = Path("chroma_store")
VECTORIZER_PATH = Path("rag_store") / "vectorizer.json"
COLLECTION_NAME = "bobby_kb"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 120
ADD_BATCH = 100

MAX_FEATURES = 20000

SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+")

# --- Токенизация ------------------------------------------------------------


def _tokens(text: str) -> list[str]:
    """Токены текста: слова в нижнем регистре с лёгким усечением окончаний.

    Слова длиннее 6 символов усекаются до 6 первых букв — это простая
    эвристика, позволяющая находить «отпуск» по запросу «отпуска» и т.п.
    """
    result = []
    for token in _TOKEN_RE.findall(text.lower()):
        result.append(token if len(token) <= 6 else token[:6])
    return result


# --- Локальный TF-IDF векторизатор ------------------------------------------

def _fit_vectorizer(documents: list[str]) -> dict:
    """Построить словарь и IDF по корпусу документов."""
    token_sets = []
    for document in documents:
        token_sets.append(set(_tokens(document)))

    doc_freq: dict[str, int] = {}
    for tokens in token_sets:
        for token in tokens:
            doc_freq[token] = doc_freq.get(token, 0) + 1

    n_docs = max(1, len(token_sets))
    # Оставляем самые частотные токены (стабильный словарь ограниченной длины)
    features = [t for t, _ in sorted(doc_freq.items(), key=lambda kv: -kv[1])[:MAX_FEATURES]]
    features.sort()
    index_of = {token: i for i, token in enumerate(features)}
    idf = [
        math.log((1 + n_docs) / (1 + doc_freq.get(token, 0))) + 1.0
        for token in features
    ]
    return {"vocab": features, "idf": idf, "_index_of": index_of}


def _load_vectorizer() -> dict | None:
    """Загрузить сохранённый словарь (после перезапуска бота)."""
    try:
        data = json.loads(VECTORIZER_PATH.read_text(encoding="utf-8"))
        data["_index_of"] = {token: i for i, token in enumerate(data["vocab"])}
        return data
    except Exception:  # noqa: BLE001
        return None


def _save_vectorizer(vectorizer: dict) -> None:
    VECTORIZER_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {"vocab": vectorizer["vocab"], "idf": vectorizer["idf"]}
    VECTORIZER_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _embed(text: str, vectorizer: dict) -> list[float]:
    """Вектор текста: TF-IDF с L2-нормализацией в размерности словаря."""
    index_of = vectorizer["_index_of"]
    idf = vectorizer["idf"]
    counts: dict[int, float] = {}
    for token in _tokens(text):
        i = index_of.get(token)
        if i is not None:
            counts[i] = counts.get(i, 0.0) + 1.0

    vocab_size = len(idf)
    vec = [0.0] * vocab_size
    norm = 0.0
    for i, count in counts.items():
        value = count * idf[i]
        vec[i] = value
        norm += value * value
    if norm > 0:
        norm = math.sqrt(norm)
        vec = [v / norm for v in vec]
    return vec


# --- Чтение файлов и разбиение ----------------------------------------------

def _read_text(path: Path) -> str:
    """Извлечь текст из файла любого поддерживаемого формата."""
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if suffix == ".docx":
        from docx import Document

        document = Document(str(path))
        return "\n".join(p.text for p in document.paragraphs)
    return ""


def _split_chunks(text: str) -> list[str]:
    """Разбить текст на фрагменты не длиннее CHUNK_SIZE символов.

    Целые абзацы объединяются, пока суммарная длина не превысит лимит;
    слишком длинный абзац режется жёстко, с перекрытием CHUNK_OVERLAP.
    """
    paragraphs = [p.strip() for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > CHUNK_SIZE:
            chunks.append(paragraph[:CHUNK_SIZE])
            paragraph = paragraph[CHUNK_SIZE - CHUNK_OVERLAP :]
        if current and len(current) + len(paragraph) + 2 > CHUNK_SIZE:
            chunks.append(current.strip())
            current = ""
        current = f"{current}\n\n{paragraph}".strip()
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _get_collection():
    if chromadb is None:
        raise RuntimeError(
            "Библиотека chromadb не установлена. Выполните: pip install chromadb"
        )
    client = chromadb.PersistentClient(path=str(DB_DIR))
    return client.get_or_create_collection(COLLECTION_NAME)


def list_knowledge_files() -> list[str]:
    """Список файлов базы знаний в папке data/."""
    if not DATA_DIR.exists():
        return []
    return sorted(p.name for p in DATA_DIR.rglob("*") if p.suffix.lower() in SUPPORTED_EXTENSIONS)


# --- Индексация и поиск ------------------------------------------------------

async def index_data_dir() -> dict:
    """Проиндексировать все файлы из data/. Возвращает статистику."""
    files = [p for p in DATA_DIR.rglob("*") if p.suffix.lower() in SUPPORTED_EXTENSIONS]
    if not files:
        return {"files": {}, "chunks": 0}

    texts: list[str] = []
    metas: list[dict] = []
    ids: list[str] = []
    per_file: dict[str, int] = {}

    for path in sorted(files):
        text = _read_text(path).strip()
        chunks = _split_chunks(text) if text else []
        per_file[path.name] = len(chunks)
        for i, chunk in enumerate(chunks):
            texts.append(chunk)
            metas.append({"source": path.name, "chunk": i})
            ids.append(f"{path.name}:{i}")

    if not texts:
        return {"files": per_file, "chunks": 0}

    # Словарь строится по текущему корпусу — /index всегда даёт согласованное состояние
    vectorizer = _fit_vectorizer(texts)
    _save_vectorizer(vectorizer)

    collection = _get_collection()
    try:
        collection.delete()
    except Exception as e:  # noqa: BLE001
        logger.warning("Не удалось очистить коллекцию перед индексацией: %s", e)

    for start in range(0, len(texts), ADD_BATCH):
        batch_texts = texts[start : start + ADD_BATCH]
        embeddings = [_embed(t, vectorizer) for t in batch_texts]
        collection.upsert(
            documents=batch_texts,
            embeddings=embeddings,
            metadatas=metas[start : start + ADD_BATCH],
            ids=ids[start : start + ADD_BATCH],
        )

    logger.info(
        "Индексация завершена: %d фрагментов из %d файлов, словарь %d слов",
        len(texts), len(files), len(vectorizer["vocab"]),
    )
    return {"files": per_file, "chunks": len(texts)}


async def search_knowledge(query: str, k: int = 3) -> list[tuple[str, dict, float]]:
    """Найти релевантные фрагменты в базе знаний.

    Возвращает список кортежей (текст_фрагмента, метаданные, расстояние).
    """
    collection = _get_collection()
    if collection.count() == 0:
        return []

    vectorizer = _load_vectorizer()
    if vectorizer is None:
        logger.warning("Словарь не найден: сначала выполните /index")
        return []

    embedding = _embed(query, vectorizer)
    n_results = min(k, collection.count())
    result = collection.query(query_embeddings=[embedding], n_results=n_results)

    hits: list[tuple[str, dict, float]] = []
    for doc, meta, dist in zip(
        result["documents"][0],
        result["metadatas"][0],
        result["distances"][0],
    ):
        hits.append((doc, meta, float(dist)))
    return hits


def rag_stats() -> dict:
    """Статистика базы знаний: проиндексированные фрагменты и файлы в data/."""
    files = list_knowledge_files()
    try:
        indexed = _get_collection().count()
    except Exception:  # noqa: BLE001
        indexed = 0
    return {"indexed_chunks": indexed, "files": files}






