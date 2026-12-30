import pytest

from util.build_color_release import assert_patch_only

STOCK = """class TuyaLocalLight:
    async def async_turn_on(self):
        current = self._unpacked_rgbhsv
        if current:
            self.write(current)
"""
PATCHED = """from homeassistant.exceptions import HomeAssistantError
class TuyaLocalLight:
    async def async_turn_on(self):
        current = self._unpacked_rgbhsv
        if not current:
            raise HomeAssistantError("recover")
        if current:
            self.write(current)
"""


def test_receipt_requires_only_the_recovery_delta():
    assert_patch_only(STOCK, PATCHED)
    with pytest.raises(ValueError, match="beyond"):
        assert_patch_only(
            STOCK, PATCHED.replace("self.write(current)", "self.write(1)")
        )


def test_receipt_rejects_removed_or_duplicate_recovery():
    with pytest.raises(ValueError, match="one recovery"):
        assert_patch_only(STOCK, STOCK)
    with pytest.raises(ValueError, match="one recovery"):
        assert_patch_only(
            STOCK,
            PATCHED.replace(
                "if current:",
                'if not current:\n            raise ValueError("other")\n        if current:',
            ),
        )
