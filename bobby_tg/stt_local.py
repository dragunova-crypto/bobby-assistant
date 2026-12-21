"""Локальное распознавание речи (faster-whisper) — запасной вариант при недоступном GigaChat STT.

Первый запуск скачивает модель (десятки МБ) и занимает до минуты; дальше модель
держится в памяти процесса и распознаёт быстро.
"""

import io
import logging

logger = logging.getLogger("bot.stt_local")

_model = None
_MODEL_SIZE = "tiny"


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        logger.info("Загружаю локальную модель распознавания речи (%s)…", _MODEL_SIZE)
        _model = WhisperModel(_MODEL_SIZE, device="cpu", compute_type="int8")
        logger.info("Локальная модель загружена")
    return _model


def transcribe_ogg(data: bytes, language: str = "ru") -> str:
    """Голосовое сообщение (ogg/oga) → текст. Синхронная, тяжёлая — вызывать через asyncio.to_thread."""
    import av
    import numpy as np

    buf = io.BytesIO(data)
    container = av.open(buf)

    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    frames = []
    for packet in container.demux():
        if not packet.stream or packet.stream.type != "audio":
            continue
        for frame in packet.decode():
            resampled = resampler.resample(frame)
            if isinstance(resampled, list):
                frames.extend(resampled)
            elif resampled is not None:
                frames.append(resampled)

    if not frames:
        raise ValueError("В аудиофайле не найдена звуковая дорожка")

    chunks = []
    for frame in frames:
        arr = frame.to_ndarray()
        if arr.dtype != np.int16:
            arr = (arr * 32767).astype(np.int16)
        chunks.append(arr.reshape(-1))

    samples = np.concatenate(chunks).astype(np.float32) / 32768.0

    model = _get_model()
    segments, _info = model.transcribe(samples, language=language)
    text = " ".join(seg.text.strip() for seg in segments).strip()
    logger.info("Локальное распознавание: %r", text)
    return text
