import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from src.common.utils import base


def test_getItemImages_removes_main_image_for_prescription_drug():
    images = [
        {"imageUrl": "/main.jpg", "isMain": True},
        {"imageUrl": "/detail.jpg", "isMain": False},
    ]

    assert base.getItemImages(images, is_rx=True) == [
        "https://img.tianditao.com/detail.jpg?x-oss-process=style/img800"
    ]


def test_getItemImages_keeps_single_main_image_for_prescription_drug():
    images = [{"imageUrl": "/main.jpg", "isMain": True}]

    assert base.getItemImages(images, is_rx=True) == [
        "https://img.tianditao.com/main.jpg?x-oss-process=style/img800"
    ]


def test_getItemImages_keeps_main_image_for_non_prescription_drug():
    images = [
        {"imageUrl": "https://cdn.example/main.jpg", "isMain": True},
        {"imageUrl": "/detail-b.jpg", "isMain": False},
    ]

    assert base.getItemImages(images) == [
        "https://cdn.example/main.jpg",
        "https://img.tianditao.com/detail-b.jpg?x-oss-process=style/img800",
    ]


def test_getItemImages_removes_main_image_only_when_is_rx_is_true():
    images = [
        {"imageUrl": "/main.jpg", "isMain": True},
        {"imageUrl": "/detail.jpg", "isMain": False},
    ]

    assert base.getItemImages(images, is_rx=False) == [
        "https://img.tianditao.com/main.jpg?x-oss-process=style/img800",
        "https://img.tianditao.com/detail.jpg?x-oss-process=style/img800",
    ]
