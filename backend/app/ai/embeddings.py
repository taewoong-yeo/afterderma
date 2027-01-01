"""임베딩(문장 → 숫자 벡터) 공급자.

Claude(Anthropic API)에는 임베딩 API 가 없다. 그래서 Anthropic 문서가 권하는 Voyage AI 를 쓴다.
- 모델: voyage-4 (2027-01 기준 범용 최신. 다국어 검색 지원, 기본 1024차원, 입력 32K 토큰)
- 가격: 100만 토큰당 $0.06, 계정마다 처음 2억 토큰 무료 (docs.voyageai.com/pricing)
- 한국어: 공식 문서가 "다국어" 라고만 하고 한국어 성능 수치는 따로 없다 → docs/ai/eval 의 검색 평가로 직접 확인한다.
- input_type: 문서를 넣을 때는 "document", 질문은 "query" 로 보내야 검색 정확도가 좋아진다.

SDK(voyageai 패키지) 대신 REST 를 httpx 로 직접 부른다: 의존성을 늘리지 않고, 테스트에서 가짜로 바꾸기 쉽다.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Protocol

import httpx

VOYAGE_URL = "https://api.voyageai.com/v1/embeddings"
DEFAULT_MODEL = "voyage-4"
DIMENSIONS = 1024  # 마이그레이션의 vector(1024) 와 같아야 한다


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str], input_type: str) -> list[list[float]]: ...


@dataclass
class VoyageEmbedder:
    api_key: str
    model: str = DEFAULT_MODEL
    timeout: float = 20.0

    def embed(self, texts, input_type):
        if not self.api_key:
            raise RuntimeError("VOYAGE_API_KEY 가 설정되지 않았습니다.")
        res = httpx.post(
            VOYAGE_URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "input": texts,
                "model": self.model,
                "input_type": input_type,
                "output_dimension": DIMENSIONS,
            },
            timeout=self.timeout,
        )
        res.raise_for_status()
        data = sorted(res.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]


@dataclass
class HashEmbedder:
    """테스트·오프라인용 가짜 임베딩. 글자 3개 묶음을 해시해서 벡터를 만든다(의미는 모른다).
    실제 의미 검색 품질을 재는 데 쓰면 안 된다. 코드 경로(적재 → 벡터 검색)가 도는지만 확인한다."""

    model: str = "hash-test"

    def embed(self, texts, input_type):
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
