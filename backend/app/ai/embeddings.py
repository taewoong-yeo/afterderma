"""임베딩(문장 → 숫자 벡터) 공급자: Gemini gemini-embedding-2.

채팅 모델과 같은 GEMINI_API_KEY 하나로 쓴다 (2027-01-02 ai.google.dev 확인).
- gemini-embedding-2: 안정판, 텍스트·이미지·영상·음성·PDF 를 한 공간에 넣는 최신 모델. 입력 최대 8,192 토큰.
  텍스트 100만 토큰당 $0.20 (무료 등급 있음). gemini-embedding-001 은 텍스트 전용 예전 모델($0.15).
- 차원: 기본 3072, 128~3072 중 고를 수 있고 권장값은 768 / 1536 / 3072 (MRL 학습이라 앞부분만 잘라 써도 됨).
  **1536 을 쓴다**: pgvector 의 HNSW 인덱스는 vector 타입이 2,000 차원까지만 된다 → 3072 는 인덱스를 못 건다.
  gemini-embedding-2 는 잘라 낸 차원도 자동으로 정규화해 준다 (001 은 직접 정규화해야 함).
- task_type 을 지원하지 않는다. 대신 글 앞에 작업 설명을 붙인다:
    질문   → "task: search result | query: {질문}"
    문서   → "title: {제목} | text: {본문}"
- 여러 글을 contents 에 그냥 나열하면 **하나로 합친** 임베딩이 나온다. 글마다 types.Content 로 감싸야
  글마다 하나씩 나온다.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Any, Protocol

DEFAULT_MODEL = "gemini-embedding-2"
DIMENSIONS = 1536  # 마이그레이션의 vector(1536) 와 같아야 한다
BATCH = 50


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str], input_type: str) -> list[list[float]]: ...


def format_input(text: str, input_type: str, title: str | None = None) -> str:
    if input_type == "query":
        return f"task: search result | query: {text}"
    return f"title: {title or 'none'} | text: {text}"


@dataclass
class GeminiEmbedder:
    api_key: str
    model: str = DEFAULT_MODEL
    _client: Any = None

    @property
    def client(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def embed(self, texts, input_type, titles: list[str] | None = None):
        from google.genai import types

        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY 가 설정되지 않았습니다.")
        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            batch = texts[start : start + BATCH]
            names = (titles or [None] * len(texts))[start : start + BATCH]
            res = self.client.models.embed_content(
                model=self.model,
                contents=[
                    types.Content(parts=[types.Part(text=format_input(t, input_type, n))])
                    for t, n in zip(batch, names, strict=True)
                ],
                config=types.EmbedContentConfig(output_dimensionality=DIMENSIONS),
            )
            out += [list(e.values) for e in res.embeddings]
        if len(out) != len(texts):
            raise RuntimeError(f"임베딩 개수가 다릅니다: {len(out)} != {len(texts)}")
        return out


@dataclass
class HashEmbedder:
    """테스트·오프라인용 가짜 임베딩. 글자 3개 묶음을 해시해서 벡터를 만든다(의미는 모른다).
    실제 의미 검색 품질을 재는 데 쓰면 안 된다. 코드 경로(적재 → 벡터 검색)가 도는지만 확인한다."""

    model: str = "hash-test"

    def embed(self, texts, input_type, titles=None):
        out = []
        for t in texts:
            v = [0.0] * DIMENSIONS
            s = t.lower()
            for i in range(max(1, len(s) - 2)):
                h = int(hashlib.md5(s[i : i + 3].encode()).hexdigest(), 16)
                v[h % DIMENSIONS] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out
