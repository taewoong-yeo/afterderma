"""시술 카탈로그(procedure_catalog) · 원리(procedure_principles) · 쿨타임(cooltime_rules) 조회와 이름 매핑.

참조 데이터는 행이 수십 개뿐이라 요청마다 통째로 읽어 메모리에서 찾는다.
매핑은 문자열 포함 검사로 한다 (openapi 2-1: "처음엔 문자열 일치로 하고, 실패하면 null").
"""

from dataclasses import dataclass, field
from typing import Any

from app.supa import Db


@dataclass
class Catalog:
    items: list[dict[str, Any]]
    principles: dict[str, dict[str, Any]]
    rules: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(cls, db: Db, *, with_rules: bool = False) -> "Catalog":
        items = db.select(
            "procedure_catalog", columns="id,canonical_name,principle_code,aliases,unit"
        )
        principles = {p["code"]: p for p in db.select("procedure_principles")}
        rules = db.select("cooltime_rules") if with_rules else []
        return cls(items, principles, rules)

    def _names(self):
        # (검색어, 카탈로그 행). 긴 이름부터 비교해야 "스킨보톡스" 가 "보톡스" 로 잘못 잡히지 않는다.
        pairs = []
        for item in self.items:
            for name in [item["canonical_name"], *(item.get("aliases") or [])]:
                pairs.append((name.lower().replace(" ", ""), item))
        return sorted(pairs, key=lambda p: -len(p[0]))

    def match(self, raw_name: str) -> dict[str, Any] | None:
        text = raw_name.lower().replace(" ", "")
        for needle, item in self._names():
            if needle and needle in text:
                return item
        return None

    def find_all(self, text: str) -> list[tuple[int, dict[str, Any]]]:
        """문장 안에서 카탈로그 시술을 모두 찾는다. (문장 내 위치, 행) 목록, 같은 시술은 한 번만."""
        lowered = text.lower()
        taken: list[tuple[int, int]] = []
        found: dict[str, tuple[int, dict[str, Any]]] = {}
        for name, item in sorted(
            (
                (n, it)
                for it in self.items
                for n in [it["canonical_name"], *(it.get("aliases") or [])]
            ),
            key=lambda p: -len(p[0]),
        ):
            start = lowered.find(name.lower())
            while start != -1:
                end = start + len(name)
                if not any(s < end and start < e for s, e in taken):
                    taken.append((start, end))
                    if item["id"] not in found:
                        found[item["id"]] = (start, item)
                    break
                start = lowered.find(name.lower(), start + 1)
        return sorted(found.values(), key=lambda p: p[0])

    def by_id(self, catalog_id: str | None) -> dict[str, Any] | None:
        if not catalog_id:
            return None
        return next((i for i in self.items if i["id"] == catalog_id), None)

    def principle(self, code: str | None) -> dict[str, Any] | None:
        return self.principles.get(code) if code else None

    def min_interval(self, from_code: str, to_code: str) -> int | None:
        for r in self.rules:
            if r["from_principle_code"] == from_code and r["to_principle_code"] == to_code:
                return int(r["min_interval_days"])
        return None
