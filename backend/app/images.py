"""업로드 이미지 검사 + EXIF 제거 + webp 변환.

왜 서버에서 다시 그리나?
- 휴대폰 사진의 EXIF 에는 촬영 위치(GPS), 기기 정보가 들어 있다. 얼굴 사진과 위치가 같이 새면 위험하다.
- 픽셀만 새 파일로 다시 저장하면 EXIF 가 통째로 빠진다 (exif= 인자를 넘기지 않음).
- 회전 정보(Orientation)는 EXIF 에 있으므로, 지우기 전에 픽셀을 실제로 돌려 둔다(exif_transpose).
- Content-Type 헤더는 브라우저가 붙인 값이라 믿을 수 없다. Pillow 로 실제로 열어서 형식을 확인한다.
"""

import io
from dataclasses import dataclass

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.errors import ApiError

MAX_BYTES = 10 * 1024 * 1024  # 10MB (openapi: JPG / PNG / WEBP, 10MB 이하)
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
PIL_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "MPO": "image/jpeg"}
MAX_SIDE = 2048  # 저장 용량을 줄이려고 긴 변을 이 크기로 줄인다
MIN_SIDE = 64  # 이보다 작으면 얼굴을 알아볼 수 없다고 보고 422

# 압축 폭탄(작은 파일이 수십억 픽셀로 풀리는 것) 방지
Image.MAX_IMAGE_PIXELS = 40_000_000


@dataclass
class CleanImage:
    data: bytes
    content_type: str
    width: int
    height: int


def read_upload(file: UploadFile, field: str) -> bytes:
    if (file.content_type or "").lower() not in ALLOWED_TYPES:
        raise ApiError(
            415, "UNSUPPORTED_MEDIA_TYPE", "JPG, PNG, WEBP 사진만 올릴 수 있어요.", field
        )
    # UploadFile.file 은 임시 파일이다. 한도보다 1바이트만 더 읽어서 초과 여부를 안다 (전체를 메모리에 올리지 않음).
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ApiError(413, "PAYLOAD_TOO_LARGE", "사진은 10MB 이하만 올릴 수 있어요.", field)
    if not data:
        raise ApiError(400, "INVALID_PARAMETER", "빈 파일입니다.", field)
    return data


def clean_image(data: bytes, field: str, *, min_side: int = MIN_SIDE) -> CleanImage:
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format or ""
            probe.verify()  # 잘린 파일, 가짜 확장자 검사
        if fmt not in PIL_FORMATS:
            raise UnidentifiedImageError(fmt)
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ApiError(
            415,
            "UNSUPPORTED_MEDIA_TYPE",
            "사진 파일을 읽을 수 없어요. JPG, PNG, WEBP 인지 확인해 주세요.",
            field,
        ) from exc

    img = ImageOps.exif_transpose(img)  # 회전 정보를 픽셀에 반영한 "새" 이미지 (EXIF 없음)
    if min(img.size) < min_side:
        raise ApiError(
            422,
            "IMAGE_QUALITY_TOO_LOW",
            "사진이 너무 작거나 흐려서 확인하기 어려워요. 밝은 곳에서 다시 찍어 주세요.",
            field,
        )
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))

    out = io.BytesIO()
    img.save(out, format="WEBP", quality=85, method=4)
    return CleanImage(out.getvalue(), "image/webp", img.width, img.height)
