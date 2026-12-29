"""Values that only this model delivers."""


async def test_values(hass, entry, fake):
    """Dashboard and ports."""
    data = entry.runtime_data.data
    assert data.model == "HPE OfficeConnect Switch 1820 8G J9979A"
    assert (data.name, data.firmware, data.cpu, data.memory) == (
        "switch4",
        "PT.02.19",
        15,
        36,
    )
    assert data.uptime == 35 * 86400 + 5 * 3600 + 57 * 60 + 44
    assert list(data.ports) == [1, 2, 3, 4]
    assert data.ports[1].description == "Bob's"
    assert (data.ports[1].speed, data.ports[1].full_duplex) == (1000, True)
    assert (data.ports[4].speed, data.ports[4].full_duplex) == (10, False)
    assert data.ports[2].enabled is False
    assert data.ports[2].tagged_vlans == {30}


async def test_save(hass, entry, fake):
    """The save button stores the configuration."""
    await entry.runtime_data.async_save()
    assert fake.saved


async def test_logout(hass, entry, fake):
    """Unloading frees the session on the switch."""
    assert len(fake.sessions) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not fake.sessions
