"""core/rag_index.py — база знаний Боби (RAG).

Две коллекции: bobby_hr и bobby_logistics.
Файлы базы: agents/bobby/kb/hr/ и agents/bobby/kb/logistics/
(формат "Вопрос: ... Ответ: ..." — чанки нарезаются по блокам).

Если chromadb не установлена или падает в рантайме — работает встроенный
фолбэк-поиск по ключевым словам: бот отвечает и без векторной базы,
а /stats честно показывает, какой движок активен.
"""
import hashlib
import re
from pathlib import Path

KB_ROOT = Path("agents/bobby/kb")
DB_PATH = Path("agents/bobby/kb/chroma_db")
ROLES = ("hr", "logistics")

try:
    import chromadb
except ImportError:
    chromadb = None

# --- заплатка для несовместимости chromadb/tokenizers ---------------------
# В некоторых версиях пакета tokenizers у объекта нет enable_truncation,
# и ONNX-эмбеддер падает при первом же upsert. Ставим заглушку: для наших
# коротких текстов усечение до 256 токенов не требуется.
if chromadb is not None:
    try:
        from chromadb.utils import embedding_functions as _ef

        _tok_cls = getattr(_ef, "ONNXMiniLM_L6_V2", None)
        if _tok_cls is not None:
            _tok = _tok_cls()
            if not hasattr(_tok, "enable_truncation"):
                _tok.enable_truncation = lambda *a, **k: None
    except Exception:
        pass
# --------------------------------------------------------------------------

_client = None
_collections: dict = {}
_fallback: dict = {"hr": [], "logistics": []}  # [{text, source}]
_chroma_broken = False  # становится True, если chroma упала в рантайме


def _get_client():
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=str(DB_PATH))
    return _client


def _collection(role: str):
    if role not in _collections:
        _collections[role] = _get_client().get_or_create_collection(
            name=f"bobby_{role}"
        )
    return _collections[role]


def _split_chunks(text: str) -> list:
    """Нарезка по блокам "Вопрос: ... Ответ: ..." (по одному Q&A на чанк)."""
    parts = re.split(r"(?=\nВопрос:)", text)
    chunks = [p.strip() for p in parts if p and p.strip()]
    if not chunks:  # файл без формата Q&A — режем по абзацам
        chunks = [p.strip() for p in text.split("\n\n") if p.strip()]
    return chunks or [text.strip()]


def index_kb() -> dict:
    """Индексирует все *.txt в kb/<роль>/. Возвращает число чанков по ролям."""
    global _chroma_broken
    result = {}
    for role in ROLES:
        role_dir = KB_ROOT / role
        chunks, metas, ids = [], [], []
        _fallback[role] = []
        if role_dir.exists():
            for fp in sorted(role_dir.glob("*.txt")):
                text = fp.read_text(encoding="utf-8", errors="replace")
                for i, chunk in enumerate(_split_chunks(text)):
                    chunks.append(chunk)
                    metas.append({"source": fp.name})
                    ids.append(
                        f"{role}_{hashlib.md5(chunk.encode()).hexdigest()[:10]}_{i}"
                    )
        _fallback[role] = [
            {"text": c, "source": m["source"]} for c, m in zip(chunks, metas)
        ]
        # ВАЖНО: переменная chromadb нигде не присваивается внутри функции,
        # иначе Python делает её локальной и падает UnboundLocalError.
        if chromadb is not None and not _chroma_broken and chunks:
            try:
                _collection(role).upsert(documents=chunks, metadatas=metas, ids=ids)
            except Exception:
                _chroma_broken = True  # дальше работаем на фолбэке
        result[role] = len(chunks)
    return result


def search(role: str, query: str, k: int = 4) -> list:
    """Возвращает [{"text", "source"}] — топ-k релевантных фрагментов."""
    global _chroma_broken
    role = role or "hr"
    # 1) ChromaDB (если жива)
    if chromadb is not None and not _chroma_broken:
        try:
            res = _collection(role).query(query_texts=[query], n_results=k)
            out = [
                {"text": t, "source": m.get("source", "?")}
                for t, m in zip(res["documents"][0], res["metadatas"][0])
            ]
            if out:
                return out
        except Exception:
            _chroma_broken = True
    # 2) фолбэк: поиск по совпадению слов
    q_words = set(re.findall(r"[а-яёa-z0-9]+", query.lower()))
    scored = []
    for item in _fallback.get(role, []):
        words = set(re.findall(r"[а-яёa-z0-9]+", item["text"].lower()))
        score = len(q_words & words)
        if score:
            scored.append((score, item))
    scored.sort(key=lambda x: -x[0])
    return [item for _, item in scored[:k]]


def stats() -> dict:
    """Статус индексации — то, что показывает /bobby/stats."""
    engine = "chromadb" if (chromadb is not None and not _chroma_broken) else "fallback"
    out = {"engine": engine}
    for role in ROLES:
        if chromadb is not None and not _chroma_broken:
            try:
                out[role] = _collection(role).count()
            except Exception:
                out[role] = len(_fallback.get(role, []))
        else:
            out[role] = len(_fallback.get(role, []))
    return out
