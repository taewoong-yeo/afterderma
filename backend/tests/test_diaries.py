"""예후 다이어리 5-1 ~ 5-5."""

import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from app.images import MAX_BYTES
from app.timeutil import today_kst
from tests.conftest import (
    MEMBER,
    MEMBER_ID,
    OTHER,
    OTHER_ID,
    grant_face_consent,
    new_uuid,
    png_bytes,
)
from tests.fakes import FakeBackend
from tests.test_auth import assert_error

BASE = "/api/v1/diaries"
ALIGN = json.dumps({"ghost_guide_on": True, "landmark_match_score": 0.9, "yaw_diff_deg": 1.5})


def create(client, headers=MEMBER, **overrides) -> dict:
    body = {
        "clinic_name": "강남 A의원",
        "performed_at": str(today_kst() - timedelta(days=4)),
        "total_paid_cost": 1_200_000,
        "procedures": [
            {
                "name": "울쎄라 프라임",
                "shot_or_volume": "300샷",
                "shot_count": 300,
                "price": 900_000,
            },
            {"name": "쥬베룩 볼륨", "shot_or_volume": "2바이알", "price": 300_000},
        ],
        **overrides,
    }
    res = client.post(BASE, json=body, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def upload(
    client, diary_id, day_offset=0, *, headers=MEMBER, data=None, ctype="image/png", align=ALIGN
):
    form = {"day_offset": str(day_offset)}
    if align is not None:
        form["alignment_meta"] = align
    return client.post(
        f"{BASE}/{diary_id}/checkups",
        data=form,
        files={"image": ("face.png", data if data is not None else png_bytes(), ctype)},
        headers=headers,
    )


# ------------------------------------------------------------------ 5-2 생성


def test_create_manual_makes_four_checkpoints(client, store):
    performed = today_kst() - timedelta(days=4)
    body = create(client, performed_at=str(performed))
    cps = body["checkpoints"]
    assert [c["day_offset"] for c in cps] == [0, 1, 4, 28]
    assert [c["due_date"] for c in cps] == [
        str(performed + timedelta(days=d)) for d in (0, 1, 4, 28)
    ]
    assert all(c["completed"] is False for c in cps)
    diary = store.rows("diaries")[0]
    assert diary["title"] == "울쎄라 프라임 + 쥬베룩 볼륨"
    assert diary["user_id"] == MEMBER_ID
    # 카탈로그 별칭으로 표준 이름 매핑
    procs = store.rows("diary_procedures")
    assert procs[0]["catalog_id"] == store.catalog_id("울쎄라")
    assert procs[1]["catalog_id"] == store.catalog_id("쥬베룩")


def test_create_from_report(client, store):
    report_id = new_uuid()
    store.rows("quote_reports").append(
        {
            "id": report_id,
            "user_id": MEMBER_ID,
            "clinic_name": "청담 B클리닉",
            "quoted_price": 1_500_000,
            "payload": {
                "clinic_env": {"clinic_name": "청담 B클리닉"},
                "_meta": {
                    "procedures": [
                        {"name": "써마지 FLX", "shot_or_volume": "600샷", "shot_count": 600}
                    ]
                },
            },
            "created_at": "2026-12-01T00:00:00+00:00",
        }
    )
    body = {"draft_report_id": report_id, "performed_at": str(today_kst())}
    res = client.post(BASE, json=body, headers=MEMBER)
    assert res.status_code == 201, res.text
    diary = store.rows("diaries")[0]
    assert diary["clinic_name"] == "청담 B클리닉"
    assert diary["source_report_id"] == report_id
    assert diary["total_paid_cost"] == 1_500_000  # 결제액을 안 보내면 견적가
    # 남의 리포트로는 만들 수 없다 (RLS 로 안 보임 → 404)
    assert_error(client.post(BASE, json=body, headers=OTHER), 404, "RESOURCE_NOT_FOUND")


@pytest.mark.parametrize(
    "patch,field",
    [
        ({"procedures": []}, "procedures"),
        ({"clinic_name": ""}, "clinic_name"),
        ({"performed_at": "2026/12/01"}, "performed_at"),
        ({"total_paid_cost": -1}, "total_paid_cost"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_create_validation(client, patch, field):
    body = {
        "clinic_name": "A",
        "performed_at": str(today_kst()),
        "procedures": [{"name": "x"}],
        **patch,
    }
    err = assert_error(client.post(BASE, json=body, headers=MEMBER), 400, "INVALID_PARAMETER")
    assert err["field"] == field


def test_create_rejects_far_future(client):
    body = {
        "clinic_name": "A",
        "performed_at": str(today_kst() + timedelta(days=200)),
        "procedures": [{"name": "x"}],
    }
    assert_error(client.post(BASE, json=body, headers=MEMBER), 400, "INVALID_PARAMETER")


# ------------------------------------------------------------------ 5-1 목록


def test_list_filters_counts_and_thumbnails(client, store):
    grant_face_consent(client)
    a = create(client, title="첫 다이어리")["diary_id"]
    b = create(client, title="둘째", performed_at=str(today_kst() - timedelta(days=40)))["diary_id"]
    create(client, headers=OTHER)  # 남의 다이어리는 세지 않는다
    assert upload(client, a, 0).status_code == 201
    assert upload(client, a, 4).status_code == 201
    settle = {"satisfaction_score": 4, "expected_duration_months": 6, "reaction_tags": []}
    assert client.post(f"{BASE}/{b}/settle", json=settle, headers=MEMBER).status_code == 200

    res = client.get(BASE, headers=MEMBER).json()
    assert res["counts"] == {"ALL": 2, "IN_RECOVERY": 1, "SETTLED": 1}
    assert [i["diary_id"] for i in res["items"]] == [a, b]  # 최근 시술일 순
    first = res["items"][0]
    assert first["thumbnails"]["d0_url"].startswith("https://storage.test/face-photos/")
    assert first["thumbnails"]["latest_url"] != first["thumbnails"]["d0_url"]
    assert first["latest_redness_relief_percent"] == 72
    assert first["day_offset"] == 4
    assert res["items"][1]["value_summary"] == "월 20만원"

    settled = client.get(f"{BASE}?status=SETTLED", headers=MEMBER).json()
    assert [i["diary_id"] for i in settled["items"]] == [b]
    assert settled["counts"]["ALL"] == 2


def test_list_pagination(client):
    ids = [
        create(client, title=f"d{i}", performed_at=str(today_kst() - timedelta(days=i)))["diary_id"]
        for i in range(3)
    ]
    page1 = client.get(f"{BASE}?limit=2", headers=MEMBER).json()
    assert [i["diary_id"] for i in page1["items"]] == ids[:2]
    page2 = client.get(f"{BASE}?limit=2&cursor={page1['next_cursor']}", headers=MEMBER).json()
    assert [i["diary_id"] for i in page2["items"]] == ids[2:]
    assert page2["next_cursor"] is None
    assert_error(client.get(f"{BASE}?cursor=@@bad", headers=MEMBER), 400, "INVALID_PARAMETER")


# ------------------------------------------------------------------ 5-3 상세


def test_detail_has_signed_urls_for_all_checkpoints(client):
    grant_face_consent(client)
    did = create(client)["diary_id"]
    upload(client, did, 0)
    upload(client, did, 1)
    second = upload(client, did, 1).json()  # 재촬영: 최신 것이 대표

    res = client.get(f"{BASE}/{did}", headers=MEMBER)
    assert res.status_code == 200
    d = res.json()
    assert d["status"] == "IN_RECOVERY" and d["settlement"] is None
    assert d["procedures"][0] == {
        "name": "울쎄라 프라임", "catalog_name": "울쎄라", "principle_code": "HIFU",
        "shot_or_volume": "300샷", "price": 900_000,
    }  # fmt: skip
    cps = {c["day_offset"]: c for c in d["checkpoints"]}
    assert cps[1]["latest_checkup"]["checkup_id"] == second["checkup_id"]
    assert cps[1]["completed"] is True and cps[4]["latest_checkup"] is None
    imgs = cps[1]["latest_checkup"]["images"]
    assert "expires=600" in imgs["current_url"] and "expires=600" in imgs["d0_base_url"]
    assert cps[0]["latest_checkup"]["vision_verdict"]["model_version"] == "mock-v0"


def test_detail_of_other_users_diary_is_404(client):
    did = create(client)["diary_id"]
    assert_error(client.get(f"{BASE}/{did}", headers=OTHER), 404, "RESOURCE_NOT_FOUND")
    assert_error(client.get(f"{BASE}/{new_uuid()}", headers=MEMBER), 404, "RESOURCE_NOT_FOUND")
    assert_error(client.get(f"{BASE}/not-a-uuid", headers=MEMBER), 400, "INVALID_PARAMETER")


# ------------------------------------------------------------------ 5-4 경과 사진


def test_checkup_requires_both_consents(client):
    did = create(client)["diary_id"]
    assert_error(upload(client, did), 403, "CONSENT_REQUIRED")
    client.post(
        "/api/v1/users/me/consents",
        json={"consent_type": "FACE_PHOTO", "policy_version": "2026-12", "granted": True},
        headers=MEMBER,
    )
    assert_error(upload(client, did), 403, "CONSENT_REQUIRED")  # 민감정보 동의가 아직 없음
    grant_face_consent(client)
    assert upload(client, did).status_code == 201
    # 철회하면 다시 막힌다
    client.post(
        "/api/v1/users/me/consents",
        json={"consent_type": "FACE_PHOTO", "policy_version": "2026-12", "granted": False},
        headers=MEMBER,
    )
    assert_error(upload(client, did), 403, "CONSENT_REQUIRED")


def test_checkup_stores_clean_webp_in_private_folder(client, store):
    grant_face_consent(client)
    did = create(client)["diary_id"]
    exif = Image.Exif()
    exif[0x010F] = "SecretPhoneMaker"  # Make
    jpeg = png_bytes(fmt="JPEG", exif=exif.tobytes())
    assert b"SecretPhoneMaker" in jpeg
    res = upload(client, did, 4, data=jpeg, ctype="image/jpeg")
    assert res.status_code == 201, res.text
    body = res.json()

    (bucket, path), data = next(iter(store.files.items()))
    assert bucket == "face-photos"
    assert path == f"{MEMBER_ID}/{did}/{body['checkup_id']}.webp"
    assert b"SecretPhoneMaker" not in data
    assert Image.open(io.BytesIO(data)).format == "WEBP"

    row = store.rows("diary_checkups")[0]
    assert row["alignment_meta"] == {
        "ghost_guide_on": True,
        "landmark_match_score": 0.9,
        "yaw_diff_deg": 1.5,
    }
    verdict = body["vision_verdict"]
    assert verdict == {
        "confidence": "HIGH",
        "match_rate_percent": 90,
        "redness_relief_percent": 72,
        "embossing_status": verdict["embossing_status"],
        "care_precaution": verdict["care_precaution"],
        "model_version": "mock-v0",
    }
    assert "엠보싱" in verdict["care_precaution"]
    assert body["day_offset"] == 4 and body["photo_purged"] is False
    assert store.rows("vision_verdicts")[0]["user_id"] == MEMBER_ID


def test_checkup_validation(client):
    grant_face_consent(client)
    did = create(client)["diary_id"]
    assert_error(upload(client, did, 4, align=None), 400, "INVALID_PARAMETER")
    assert_error(upload(client, did, 4, align="{bad json"), 400, "INVALID_PARAMETER")
    assert_error(upload(client, did, 3), 400, "INVALID_PARAMETER")  # 0/1/4/28 만
    assert_error(
        upload(client, did, data=b"GIF89a....", ctype="image/gif"), 415, "UNSUPPORTED_MEDIA_TYPE"
    )
    assert_error(upload(client, did, data=b"not really a png"), 415, "UNSUPPORTED_MEDIA_TYPE")
    assert_error(upload(client, did, data=b"\0" * (MAX_BYTES + 1)), 413, "PAYLOAD_TOO_LARGE")
    assert_error(upload(client, did, data=png_bytes(size=(40, 40))), 422, "IMAGE_QUALITY_TOO_LOW")
    assert_error(upload(client, new_uuid()), 404, "RESOURCE_NOT_FOUND")


def test_checkup_on_other_users_diary_is_404(client):
    grant_face_consent(client, OTHER)
    did = create(client)["diary_id"]
    assert_error(upload(client, did, headers=OTHER), 404, "RESOURCE_NOT_FOUND")


def test_checkup_rate_limit_30_per_hour(client, store):
    grant_face_consent(client)
    did = create(client)["diary_id"]
    now = datetime.now(UTC)
    for i in range(30):
        store.rows("diary_checkups").append(
            {"id": f"c{i}", "user_id": MEMBER_ID, "diary_id": did, "checkpoint_id": "x", "day_offset": 0,
             "image_path": f"p{i}", "created_at": (now - timedelta(minutes=50 - i)).isoformat(),
             "captured_at": now.isoformat()}
        )  # fmt: skip
    res = upload(client, did)
    assert_error(res, 429, "RATE_LIMITED")
    assert 500 <= int(res.headers["retry-after"]) <= 11 * 60
    # 다른 사람의 업로드는 내 한도에 들어가지 않는다
    grant_face_consent(client, OTHER)
    other = create(client, headers=OTHER)["diary_id"]
    assert upload(client, other, headers=OTHER).status_code == 201


def test_checkup_without_server_key_is_clear_500(client, backend: FakeBackend):
    grant_face_consent(client)
    did = create(client)["diary_id"]
    backend.with_admin = False
    err = assert_error(upload(client, did), 500, "INTERNAL_ERROR")
    assert "SUPABASE_SECRET_KEY" in err["message"]


def test_checkup_after_settle_is_409(client):
    grant_face_consent(client)
    did = create(client)["diary_id"]
    settle = {"satisfaction_score": 4, "expected_duration_months": 6, "reaction_tags": []}
    client.post(f"{BASE}/{did}/settle", json=settle, headers=MEMBER)
    assert_error(upload(client, did), 409, "DIARY_ALREADY_SETTLED")


# ------------------------------------------------------------------ 5-5 정산


def test_settle_math_and_memory_sync(client, store):
    did = create(client)["diary_id"]
    body = {"satisfaction_score": 4, "expected_duration_months": 9, "actual_downtime_days": 3,
            "reaction_tags": ["#볼패임없음", "#속건조개선"]}  # fmt: skip
    res = client.post(f"{BASE}/{did}/settle", json=body, headers=MEMBER)
    assert res.status_code == 200, res.text
    s = res.json()
    assert s["monthly_cost"] == 133_333  # 1,200,000 / 9 = 133,333.3 → 반올림
    # 샷 수는 울쎄라에만 있다 → 샷 수를 아는 시술(울쎄라)의 가격 / 샷 수 = 900,000 / 300
    assert s["cost_per_shot"] == 3000
    assert s["memory_synced"] is True
    assert s["settled_at"].endswith("+09:00")
    assert s["efficiency_summary"] == "월 13만원 꼴 (기대 유지 9개월 기준)"

    history = store.rows("memory_histories")[0]
    assert history["id"] == s["history_id"]
    assert history["source"] == "DIARY" and history["diary_id"] == did
    assert history["catalog_id"] == store.catalog_id("울쎄라")
    assert history["reaction_tags"] == ["#볼패임없음", "#속건조개선"]
    # 회복 계수 = 3일 / HIFU 평균(0~3일 → 1.5일) = 2.0, 서버 키로 저장
    assert s["personal_recovery_factor"] == 2.0
    assert store.rows("skin_preferences")[0]["personal_recovery_factor"] == 2.0

    detail = client.get(f"{BASE}/{did}", headers=MEMBER).json()
    assert detail["status"] == "SETTLED"
    assert detail["settlement"]["history_id"] == s["history_id"]
    assert detail["settlement"]["monthly_cost"] == 133_333

    assert_error(
        client.post(f"{BASE}/{did}/settle", json=body, headers=MEMBER), 409, "DIARY_ALREADY_SETTLED"
    )


def test_settle_compares_with_previous_same_principle(client):
    old = create(client, title="지난 슈링크", performed_at=str(today_kst() - timedelta(days=200)),
                 total_paid_cost=600_000, procedures=[{"name": "슈링크", "shot_count": 300}])["diary_id"]  # fmt: skip
    client.post(f"{BASE}/{old}/settle", json={"satisfaction_score": 3, "expected_duration_months": 3, "reaction_tags": []}, headers=MEMBER)  # fmt: skip
    new = create(
        client, total_paid_cost=900_000, procedures=[{"name": "울쎄라", "shot_count": 300}]
    )["diary_id"]
    s = client.post(f"{BASE}/{new}/settle", json={"satisfaction_score": 5, "expected_duration_months": 6, "reaction_tags": []}, headers=MEMBER).json()  # fmt: skip
    # 지난: 600,000/3 = 200,000  이번: 900,000/6 = 150,000 → 25% 낮음
    assert s["monthly_cost"] == 150_000
    assert s["cost_per_shot"] == 3000
    assert s["efficiency_summary"] == "지난 지난 슈링크 대비 월 비용 25% 낮음"


def test_settle_without_paid_cost(client):
    did = create(client, total_paid_cost=None, procedures=[{"name": "리쥬란"}])["diary_id"]
    s = client.post(f"{BASE}/{did}/settle", json={"satisfaction_score": 2, "expected_duration_months": 1, "reaction_tags": []}, headers=MEMBER).json()  # fmt: skip
    assert s["monthly_cost"] is None and s["cost_per_shot"] is None
    assert s["personal_recovery_factor"] == 1.0


@pytest.mark.parametrize(
    "patch",
    [
        {"satisfaction_score": 6},
        {"expected_duration_months": 0},
        {"reaction_tags": ["태그에샵없음"]},
        {"reaction_tags": ["#a"] * 11},
        {"actual_downtime_days": 61},
    ],
)
def test_settle_validation(client, patch):
    did = create(client)["diary_id"]
    body = {"satisfaction_score": 4, "expected_duration_months": 6, "reaction_tags": [], **patch}
    assert_error(
        client.post(f"{BASE}/{did}/settle", json=body, headers=MEMBER), 400, "INVALID_PARAMETER"
    )


def test_settle_other_users_diary_is_404(client, store):
    did = create(client)["diary_id"]
    body = {"satisfaction_score": 4, "expected_duration_months": 6, "reaction_tags": []}
    assert_error(
        client.post(f"{BASE}/{did}/settle", json=body, headers=OTHER), 404, "RESOURCE_NOT_FOUND"
    )
    assert store.rows("diaries")[0]["status"] == "IN_RECOVERY"
    assert all(h["user_id"] != OTHER_ID for h in store.rows("memory_histories"))
