"""Hợp đồng của dự báo F6 (FR17, MT7) — docs/plan/30-ai.md §6. Trọng tâm: KHÔNG rò rỉ nhãn."""

from src.forecast.features import FORBIDDEN_FEATURE_FIELDS
from src.models.charging import ChargingSession


def test_label_is_forbidden_as_feature():
    """FR17: giờ rút thật là NHÃN — không bao giờ là đầu vào."""
    assert "unplug_time" in FORBIDDEN_FEATURE_FIELDS


def test_forbidden_fields_exist_on_the_session_model():
    """Đổi tên field ở ChargingSession mà quên sửa danh sách cấm thì danh sách cấm thành vô nghĩa."""
    assert FORBIDDEN_FEATURE_FIELDS <= set(ChargingSession.model_fields)
