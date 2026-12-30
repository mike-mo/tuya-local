"""Color-cache contracts exercised against the actual driver and HA services."""

from base64 import b64encode
from itertools import permutations
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.components.light import DATA_COMPONENT
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from custom_components.tuya_local.helpers.device_config import (
    TuyaDeviceConfig,
    TuyaEntityConfig,
)
from custom_components.tuya_local.light import TuyaLocalLight

PROFILES = [
    ("zigbee_smart_bulb.yaml", "1", "2", "3", "4", "5"),
    ("rgbcw_lightbulb.yaml", "20", "21", "22", "23", "24"),
]


def make_light(config, dps):
    """Mock only transport; use the real entity, config, codecs and properties."""
    device = Mock()
    device.get_property.side_effect = dps.get
    device.has_returned_state = True
    device.unique_id = "color_recovery_fixture"
    device.name = "Color recovery fixture"
    device.device_info = {}
    device.async_set_properties = AsyncMock()
    device.async_refresh = AsyncMock()
    device.async_unregister_entity = AsyncMock()
    return TuyaLocalLight(device, config)


def packed_light(names, raw_value, rawtype="hex"):
    formats = [
        {
            "name": name,
            "bytes": 2 if name in ("h", "s", "v") else 1,
            "range": {
                "min": 0,
                "max": 360 if name == "h" else 1000 if name in ("s", "v") else 255,
            },
        }
        for name in names
    ]
    config = TuyaEntityConfig(
        Mock(),
        {
            "entity": "light",
            "name": "Color recovery fixture",
            "dps": [
                {"id": "1", "name": "switch", "type": "boolean"},
                {
                    "id": "2",
                    "name": "rgbhsv",
                    "type": rawtype,
                    "format": formats,
                },
            ],
        },
    )
    dps = {"1": True, "2": raw_value}
    return make_light(config, dps), dps


def profile_light(profile, raw_value=None, power=True):
    filename, switch, mode, brightness, temperature, color = profile
    config = next(
        entity
        for entity in TuyaDeviceConfig(filename).all_entities()
        if entity.entity == "light"
    )
    dps = {
        switch: power,
        mode: "colour",
        brightness: 210,
        temperature: 216,
        color: raw_value,
    }
    return make_light(config, dps), dps


@pytest.mark.parametrize("raw_value", [None, "", "ff00"])
@pytest.mark.parametrize(
    "names",
    [*permutations(("r", "g", "b")), ("h", "s", "v"), ("r", "g", "b", "h", "s", "v")],
)
async def test_complete_request_recovers_all_computable_packed_fields(names, raw_value):
    light, dps = packed_light(names, raw_value)
    await light.async_turn_on(hs_color=(120, 100), brightness=64)

    expected = {
        "r": "00",
        "g": "40",
        "b": "00",
        "h": "0078",
        "s": "03e8",
        "v": "00fb",
    }
    light._device.async_set_properties.assert_awaited_once_with(
        {"2": "".join(expected[name] for name in names)}
    )
    assert dps["2"] == raw_value
    assert light.hs_color is None


@pytest.mark.parametrize("raw_value", [None, "", "ff00"])
@pytest.mark.parametrize("params", [{"hs_color": (120, 100)}, {"brightness": 64}])
async def test_incomplete_recovery_fails_before_any_transport_write(raw_value, params):
    light, dps = packed_light(("h", "s", "v"), raw_value)
    with pytest.raises(HomeAssistantError, match="supply both hs_color and brightness"):
        await light.async_turn_on(**params)
    light._device.async_set_properties.assert_not_awaited()
    assert dps == {"1": True, "2": raw_value}


async def test_unknown_packed_field_is_not_invented_but_valid_cache_is_preserved():
    light, dps = packed_light(("r", "g", "b", "extra"), None)
    with pytest.raises(HomeAssistantError, match="without guessing"):
        await light.async_turn_on(hs_color=(120, 100), brightness=64)
    light._device.async_set_properties.assert_not_awaited()

    dps["2"] = "ff000011"
    await light.async_turn_on(hs_color=(120, 100), brightness=64)
    light._device.async_set_properties.assert_awaited_once_with({"2": "00400011"})


@pytest.mark.parametrize("rawtype", ["hex", "base64"])
async def test_malformed_rgb_can_recover_then_follow_real_reports(rawtype):
    raw = "ff00" if rawtype == "hex" else b64encode(b"\xff\x00").decode()
    light, dps = packed_light(("r", "g", "b"), raw, rawtype)
    assert light.hs_color is None
    assert light.is_on is True
    await light.async_turn_on(hs_color=(120, 100), brightness=64)
    expected = "004000" if rawtype == "hex" else b64encode(b"\x00\x40\x00").decode()
    light._device.async_set_properties.assert_awaited_once_with({"2": expected})

    assert light.hs_color is None
    dps["2"] = expected
    assert light.hs_color == (120, 100)
    dps["1"] = False
    assert light.is_on is False


@pytest.mark.parametrize("profile", PROFILES, ids=["zigbee", "rgbcw"])
@pytest.mark.parametrize("raw_value", [None, "", "ff00"])
@pytest.mark.parametrize("power", [False, True])
async def test_real_device_profiles_recover_without_overwriting_white_settings(
    profile, raw_value, power
):
    light, dps = profile_light(profile, raw_value, power)
    _, switch, _, brightness, temperature, color = profile
    before = dps.copy()
    await light.async_turn_on(hs_color=(120, 100), brightness=64)
    expected = {color: "007803e800fb"}
    if not power:
        expected[switch] = True
    light._device.async_set_properties.assert_awaited_once_with(expected)
    assert dps == before
    assert brightness not in expected
    assert temperature not in expected


@pytest.mark.parametrize("profile", PROFILES, ids=["zigbee", "rgbcw"])
@pytest.mark.parametrize(
    ("params", "expected_color"),
    [
        ({"brightness": 64}, "001e01f400fb"),
        ({"hs_color": (120, 100)}, "007803e801f6"),
        ({"hs_color": (120, 100), "brightness": 64}, "007803e800fb"),
    ],
)
async def test_valid_cache_retains_partial_and_complete_command_behavior(
    profile, params, expected_color
):
    light, _ = profile_light(profile, "001e01f401f4")
    await light.async_turn_on(**params)
    light._device.async_set_properties.assert_awaited_once_with(
        {profile[-1]: expected_color}
    )


@pytest.mark.parametrize("profile", PROFILES, ids=["zigbee", "rgbcw"])
async def test_power_and_effect_only_commands_do_not_require_color_cache(profile):
    light, dps = profile_light(profile, power=False)
    _, switch, mode, _, _, _ = profile
    await light.async_turn_on()
    light._device.async_set_properties.assert_awaited_once_with({switch: True})

    light._device.async_set_properties.reset_mock()
    dps[switch] = True
    await light.async_turn_on(effect=light.effect_list[0])
    light._device.async_set_properties.assert_awaited_once_with({mode: "scene"})

    light._device.async_set_properties.reset_mock()
    await light.async_turn_off()
    light._device.async_set_properties.assert_awaited_once_with({switch: False})


@pytest.mark.parametrize("profile", PROFILES, ids=["zigbee", "rgbcw"])
@pytest.mark.parametrize("raw_value", [None, "ff00"])
async def test_ha_service_recovers_and_publishes_device_reports(
    hass, profile, raw_value
):
    light, dps = profile_light(profile, raw_value, power=False)
    _, switch, mode, _, _, color = profile
    light.entity_id = "light.color_recovery_fixture"

    assert await async_setup_component(hass, "light", {"light": []})
    await hass.data[DATA_COMPONENT].async_add_entities([light])
    await hass.async_block_till_done()

    state = hass.states.get(light.entity_id)
    assert state.state == "off"
    assert state.attributes["hs_color"] is None

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": light.entity_id, "hs_color": [120, 100], "brightness": 64},
        blocking=True,
    )
    await hass.async_block_till_done()
    light._device.async_set_properties.assert_awaited_once_with(
        {switch: True, color: "007803e800fb"}
    )
    assert hass.states.get(light.entity_id).state == "off"
    assert dps[switch] is False

    dps.update({switch: True, color: "007803e800fb"})
    light.async_write_ha_state()
    await hass.async_block_till_done()
    state = hass.states.get(light.entity_id)
    assert state.state == "on"
    assert state.attributes["hs_color"] == (120, 100)
    assert state.attributes["brightness"] == 64

    dps[mode] = "white"
    light.async_write_ha_state()
    await hass.async_block_till_done()
    state = hass.states.get(light.entity_id)
    assert state.attributes["color_mode"] == "color_temp"
    assert state.attributes["color_temp_kelvin"] == pytest.approx(3521, abs=1)
    assert state.attributes["brightness"] == 52

    await hass.services.async_call(
        "light", "turn_off", {"entity_id": light.entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert light._device.async_set_properties.await_args.args == ({switch: False},)
    assert hass.states.get(light.entity_id).state == "on"
    dps[switch] = False
    light.async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(light.entity_id).state == "off"
