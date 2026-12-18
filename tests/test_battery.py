from iflasher.battery import Level, cycle_limit, parse_battery

DEVICE = {"DeviceName": "Test", "ProductType": "iPhone14,5", "ProductVersion": "18.1"}


def levels(report):
    return {f.title.split(":")[0]: f.level for f in report.findings}


def test_healthy_original_battery():
    ioreg = {
        "Serial": "F8Y12345ABCD", "CycleCount": 210, "DesignCapacity": 3227,
        "AppleRawMaxCapacity": 2990, "CurrentCapacity": 76, "Temperature": 2950,
        "Voltage": 3950, "IsCharging": False,
    }
    r = parse_battery(ioreg, DEVICE)
    assert r.health_percent == 92.7
    assert r.temperature_c == 29.5
    assert all(f.level == Level.OK for f in r.findings)


def test_values_from_battery_data_and_ios_percent():
    ioreg = {"BatteryData": {"Serial": "ABC", "CycleCount": 600, "DesignCapacity": 3000,
                             "MaximumCapacityPercent": 78}}
    r = parse_battery(ioreg, DEVICE)
    assert r.health_percent == 78 and r.health_source.startswith("iOS")
    found = levels(r)
    assert found["Износ"] == Level.PROBLEM
    assert found["Циклов"] == Level.WARNING


def test_aftermarket_battery_without_serial():
    r = parse_battery({"Serial": "", "CycleCount": 0, "DesignCapacity": 3200,
                       "AppleRawMaxCapacity": 3600}, DEVICE)
    found = levels(r)
    assert found["Серийный номер АКБ не читается"] == Level.PROBLEM
    assert found["Подозрительное здоровье"] == Level.WARNING


def test_reset_cycle_counter_and_hot():
    r = parse_battery({"Serial": "X1", "CycleCount": 0, "DesignCapacity": 3000,
                       "AppleRawMaxCapacity": 2550, "Temperature": 4300}, DEVICE)
    found = levels(r)
    assert found["0 циклов при заметном износе"] == Level.WARNING
    assert found["Высокая температура"] == Level.WARNING


def test_cycle_limit_by_model():
    assert cycle_limit("iPhone14,5") == 500   # iPhone 13
    assert cycle_limit("iPhone15,2") == 500   # iPhone 14 Pro
    assert cycle_limit("iPhone15,4") == 1000  # iPhone 15
    assert cycle_limit("iPhone17,1") == 1000  # iPhone 16 Pro
    assert cycle_limit(None) == 500


def test_pairing_state_and_profile():
    from iflasher.battery import PairingState, battery_profile, pairing_state

    ioreg_ok = {"Serial": "F8Y12345ABCD", "CycleCount": 210, "DesignCapacity": 3227,
                "AppleRawMaxCapacity": 2990, "CurrentCapacity": 76, "ManufactureDate": "2021-09"}
    r = parse_battery(ioreg_ok, DEVICE)
    assert pairing_state(r) == PairingState.PAIRED
    prof = battery_profile(ioreg_ok, r)
    assert prof["battery"]["serial"] == "F8Y12345ABCD"
    assert prof["battery"]["cycle_count"] == 210
    assert prof["raw_ioregistry"]["ManufactureDate"] == "2021-09"
    assert prof["raw_ioregistry"]["Serial"] == "F8Y12345ABCD"

    r_bad = parse_battery({"Serial": "", "CurrentCapacity": 50}, DEVICE)
    assert pairing_state(r_bad) == PairingState.UNKNOWN_PART

    # Серийник есть, но iOS не отдала здоровье и нет ёмкостей — состояние неясно.
    r_unc = parse_battery({"Serial": "ABC123"}, DEVICE)
    assert pairing_state(r_unc) == PairingState.UNCERTAIN


def test_profile_encodes_bytes():
    from iflasher.battery import battery_profile

    ioreg = {"Serial": "X1", "ManufacturerData": b"\x01\x02\xab"}
    prof = battery_profile(ioreg, parse_battery(ioreg, DEVICE))
    assert prof["raw_ioregistry"]["ManufacturerData"] == "0102ab"
