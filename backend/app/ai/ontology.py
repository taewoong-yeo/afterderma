"""시술 온톨로지(계보) 활용: 이름 정규화, 같은 원리 경고, 쿨타임, RAG 질문 확장.

온톨로지 = "무엇이 무엇의 한 종류인가" 를 적어 둔 지도. 우리 DB 에서는 3단이다.

    별칭(aliases)  →  표준 제품(procedure_catalog)  →  원리(procedure_principles)
    "슈링크 유니버스" →  슈링크                       →  HIFU (SMAS 층, 다운타임 0~3일)
                                                        ↘ 같은 원리의 형제: 울쎄라, 리니어지, 브이로
    원리 ↔ 원리 사이의 간격 규칙: cooltime_rules (HA_FILLER → HIFU 14일 …)

LLM 이 이름을 "감으로" 맞히게 두지 않고, 이 지도를 코드로 따라가서 결정적인(항상 같은) 사실을 건넨다.
설명: docs/ai/ontology.md
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.catalog import Catalog
from app.timeutil import parse_date

# 질문 속 의도 단어 → 지식 문서 소제목. 지식 문서가 모두 같은 소제목 6개로 쓰여 있어서 가능한 확장이다.
SECTION_HINTS: list[tuple[tuple[str, ...], str]] = [
    (("층", "깊이", "깊게"), "작용 깊이"),
    (
        (
            "붓기",
            "멍",
            "딱지",
            "엠보싱",
            "오돌토돌",
            "언제까지",
            "며칠",
            "D+",
            "다운타임",
            "빠질",
            "전에받아도",
            "남았",
            "효과",
            "없어지",
        ),
        "회복 경과",
    ),  # fmt: skip
    (("간격", "언제받", "언제부터", "또받", "몇주", "바로", "다음은"), "시술 간 간격"),
    (("사우나", "떼도", "세안", "화장", "운동", "음주", "술"), "주의사항"),
    (("부작용", "빨갛", "하얗", "아파", "열이"), "흔한 반응과 부작용"),
    (("원리", "같은", "비슷한"), "원리"),
]


@dataclass
class Normalized:
    raw: str
    canonical_name: str
    catalog_id: str
    principle_code: str
    principle_name: str
    skin_layer: str | None
    downtime_days_max: int
    siblings: list[str]  # 같은 원리의 다른 제품

    def to_dict(self) -> dict[str, Any]:
        return {
            "input": self.raw,
            "canonical_name": self.canonical_name,
            "principle_code": self.principle_code,
            "principle_name": self.principle_name,
            "skin_layer": self.skin_layer,
            "downtime_days_max": self.downtime_days_max,
            "same_principle_products": self.siblings,
        }


@dataclass
class Ontology:
    catalog: Catalog

    # ---------------------------------------------------------------- 이름 정규화
    def normalize(self, raw_name: str) -> Normalized | None:
        item = self.catalog.match(raw_name)
        return self._wrap(raw_name, item) if item else None

    def find_in_text(self, text: str) -> list[Normalized]:
        return [self._wrap(text, item) for _, item in self.catalog.find_all(text)]

    def _wrap(self, raw: str, item: dict) -> Normalized:
        p = self.catalog.principle(item["principle_code"]) or {}
        return Normalized(
            raw=raw,
            canonical_name=item["canonical_name"],
            catalog_id=item["id"],
            principle_code=item["principle_code"],
            principle_name=p.get("name_ko") or item["principle_code"],
            skin_layer=p.get("skin_layer"),
            downtime_days_max=int(p.get("downtime_days_max") or 0),
            siblings=self.siblings(item["principle_code"], exclude=item["canonical_name"]),
        )

    def siblings(self, principle_code: str, exclude: str | None = None) -> list[str]:
        return [
            i["canonical_name"]
            for i in self.catalog.items
            if i["principle_code"] == principle_code and i["canonical_name"] != exclude
        ]

    # ---------------------------------------------------------------- RAG 질문 확장
    def expand_query(
        self,
        text: str,
        context_procedures: list[str] | None = None,
        section_hints: bool = True,
    ) -> tuple[str, list[str]]:
        """질문에 나온 제품 이름을 원리 이름·형제 제품으로 넓힌다.

        예) "슈링크 D+4 붓기" → "슈링크 D+4 붓기 고강도 집속 초음파(HIFU) 울쎄라 리니어지 브이로 회복 경과", ["HIFU"]
        지식 문서는 원리 단위로 쓰여 있어서(hifu.md), 제품 이름만으로는 키워드 검색이 놓칠 수 있다.
        돌려주는 원리 목록으로 검색 범위도 좁힌다(다른 원리 문서가 섞이지 않게).

        context_procedures: 질문에 시술 이름이 없을 때 쓸 "지금 회복 중인 시술" (예: "D+4인데 붓기 정상이야?").
        질문의 의도 단어(붓기, 간격, 층 …)는 지식 문서의 소제목 이름으로 바꿔 덧붙인다(SECTION_HINTS).
        """
        found = self.find_in_text(text)
        if not found and context_procedures:
            found = [n for name in context_procedures if (n := self.normalize(name))]
        extra: list[str] = []
        for n in found:
            extra += [n.canonical_name, n.principle_name, *n.siblings]
        compact = text.replace(" ", "")
        if section_hints:
            extra += [sec for hints, sec in SECTION_HINTS if any(h in compact for h in hints)]
        principles = list(dict.fromkeys(n.principle_code for n in found))
        return " ".join([text, *dict.fromkeys(extra)]), principles

    # ---------------------------------------------------------------- 쿨타임
    def check_cooltime(
        self,
        past: list[dict[str, Any]],
        planned_principle: str,
        planned_date: date,
    ) -> list[dict[str, Any]]:
        """past: [{"name", "date"(date), "principle"}]. 규칙을 어기는 지난 시술마다 한 줄.

        예) 11월 20일 필러 → 12월 1일 울쎄라 예정: HA_FILLER→HIFU 14일 규칙 → 12월 4일부터 가능
        """
        out = []
        for ev in past:
            days = self.catalog.min_interval(ev["principle"], planned_principle)
            if days is None:
                continue
            ready = ev["date"] + timedelta(days=days)
            out.append(
                {
                    "past_procedure": ev["name"],
                    "past_date": ev["date"].isoformat(),
                    "rule": f"{ev['principle']} → {planned_principle} 최소 {days}일",
                    "earliest_date": ready.isoformat(),
                    "ok": planned_date >= ready,
                }
            )
        return out

    def same_principle(self, past: list[dict[str, Any]], principle: str) -> list[dict[str, Any]]:
        """같은 원리 이력: "슈링크 했던 사람이 울쎄라 견적" 처럼 이름은 달라도 같은 원리."""
        return [
            {"name": ev["name"], "date": ev["date"].isoformat(), "principle": ev["principle"]}
            for ev in past
            if ev["principle"] == principle
        ]


def past_events(catalog: Catalog, histories: list[dict], diaries: list[dict]) -> list[dict]:
    """memory_histories + 회복 중 다이어리의 시술 → [{"name", "date", "principle"}] (원리를 아는 것만)."""
    out = []
    for h in histories:
        item = catalog.by_id(h.get("catalog_id")) or catalog.match(
            h.get("procedure_raw_name") or ""
        )
        if item:
            out.append(
                {
                    "name": h["procedure_raw_name"],
                    "date": parse_date(h["performed_at"]),
                    "principle": item["principle_code"],
                }
            )
    for d in diaries:
        for p in d.get("procedures") or []:
            item = catalog.by_id(p.get("catalog_id")) or catalog.match(p.get("raw_name") or "")
            if item:
                out.append(
                    {
                        "name": p["raw_name"],
                        "date": parse_date(d["performed_at"]),
                        "principle": item["principle_code"],
                    }
                )
    return out
