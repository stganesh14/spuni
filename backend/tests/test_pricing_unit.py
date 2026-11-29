import pytest
from pydantic import ValidationError

from app.schemas.admin import StoreSettingsIn
from app.services.pricing import gst_rate_for

GST_SLABS = [
    {"max_price_paise": 200000, "rate_percent": 3},
    {"max_price_paise": 1000000, "rate_percent": 5},
    {"max_price_paise": None, "rate_percent": 18},
]


def settings_payload(gst_slabs=GST_SLABS):
    return {
        "wallet_max_redeem_percent": 20,
        "wallet_cash_value_paise": 100,
        "wallet_tier_1_limit_paise": 100000,
        "wallet_tier_2_limit_paise": 200000,
        "wallet_tier_3_limit_paise": 300000,
        "wallet_tier_1_percent": 3,
        "wallet_tier_2_percent": 3,
        "wallet_tier_3_percent": 3,
        "wallet_tier_4_percent": 3,
        "shipping_flat_paise": 15000,
        "free_shipping_threshold_paise": 300000,
        "gift_wrap_paise": 9900,
        "personalization_fee_paise": 19900,
        "gst_slabs": gst_slabs,
        "gift_card_min_paise": 10000,
        "gift_card_max_paise": 1000000,
        "gift_card_validity_days": 365,
        "support_email": "support@example.com",
        "support_phone": "9876543210",
        "header_text_1": "Welcome",
        "header_text_2": "Sustainable leather",
        "customization_marquee_text": "Made with care",
    }


def test_gst_price_caps_are_inclusive_and_next_range_starts_above():
    assert gst_rate_for(200000, GST_SLABS) == 3
    assert gst_rate_for(200001, GST_SLABS) == 5
    assert gst_rate_for(1000000, GST_SLABS) == 5
    assert gst_rate_for(1000001, GST_SLABS) == 18


def test_admin_can_configure_additional_gst_ranges():
    slabs = [
        {"max_price_paise": 200000, "rate_percent": 3},
        {"max_price_paise": 500000, "rate_percent": 4},
        {"max_price_paise": 1000000, "rate_percent": 5},
        {"max_price_paise": None, "rate_percent": 18},
    ]
    settings = StoreSettingsIn.model_validate(settings_payload(slabs))
    assert len(settings.gst_slabs) == 4


@pytest.mark.parametrize(
    "slabs",
    [
        [{"max_price_paise": 200000, "rate_percent": 3}],
        [
            {"max_price_paise": 500000, "rate_percent": 3},
            {"max_price_paise": 200000, "rate_percent": 5},
            {"max_price_paise": None, "rate_percent": 18},
        ],
    ],
)
def test_admin_rejects_gst_ranges_without_one_ordered_open_final_band(slabs):
    with pytest.raises(ValidationError):
        StoreSettingsIn.model_validate(settings_payload(slabs))
