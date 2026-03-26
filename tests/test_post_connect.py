"""Targeted tests for post-connect stability fixes."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from custom_components.ocpp.chargepoint import ChargePoint as BaseChargePoint
from custom_components.ocpp.enums import ConfigurationKey
from custom_components.ocpp.ocppv16 import ChargePoint as ChargePointV16
from ocpp.v16.enums import ConfigurationStatus


async def test_schedule_post_connect_ignores_duplicate_triggers(hass):
    """Only schedule one post-connect task per active connection."""
    cp = BaseChargePoint.__new__(BaseChargePoint)
    cp.id = "test_cpid"
    cp.hass = hass
    cp.post_connect_success = False
    cp._post_connect_task = None

    started = asyncio.Event()
    release = asyncio.Event()

    async def fake_post_connect(reason: str):
        started.set()
        await release.wait()

    cp.post_connect = fake_post_connect

    with patch.object(hass, "async_create_task", wraps=hass.async_create_task) as create:
        cp.schedule_post_connect("boot notification")
        cp.schedule_post_connect("monitor backstop")
        await asyncio.wait_for(started.wait(), timeout=1)
        assert create.call_count == 1

    release.set()
    await asyncio.gather(cp._post_connect_task, return_exceptions=False)


async def test_get_heartbeat_interval_timeout_is_non_fatal():
    """Continue post-connect when HeartbeatInterval cannot be queried."""
    cp = ChargePointV16.__new__(ChargePointV16)
    cp.id = "test_cpid"
    cp.get_configuration = AsyncMock(side_effect=TimeoutError)

    await cp.get_heartbeat_interval()

    cp.get_configuration.assert_awaited_once_with(
        ConfigurationKey.heartbeat_interval.value
    )


async def test_get_supported_measurands_autodetect_skips_follow_up_query():
    """Avoid querying MeterValuesSampledData again after autodetection."""
    cp = ChargePointV16.__new__(ChargePointV16)
    cp.id = "test_cpid"
    cp.settings = SimpleNamespace(
        monitored_variables="Current.Import,Voltage",
        monitored_variables_autoconfig=True,
    )
    cp._requires_reboot = False
    cp.notify_ha = AsyncMock()
    cp.call = AsyncMock(
        side_effect=[
            SimpleNamespace(status=ConfigurationStatus.accepted),
            SimpleNamespace(status=ConfigurationStatus.accepted),
            SimpleNamespace(status=ConfigurationStatus.accepted),
        ]
    )
    cp.get_configuration = AsyncMock(
        side_effect=AssertionError("get_configuration should not be called")
    )

    result = await cp.get_supported_measurands()

    assert result == "Current.Import,Voltage"
    assert cp.call.await_count == 3
    assert [item.args[0].value for item in cp.call.await_args_list] == [
        "Current.Import",
        "Voltage",
        "Current.Import,Voltage",
    ]
    cp.get_configuration.assert_not_awaited()
