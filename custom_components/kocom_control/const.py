DOMAIN = "kocom_control"
CONF_IP = "ip"
CONF_PHONE = "phone"
SCAN_INTERVAL_SECONDS = 30

# 에너지 사용량은 30초마다 물어볼 필요가 없어 따로 주기를 둔다(기본 30분).
# 30초 상태 폴링 안에서 이 주기를 넘겼을 때만 조회한다.
ENERGY_SCAN_INTERVAL_SECONDS = 1800

# 월패드 실측 기준 (2026-12-15): 거실 조명 2채널, 난방 거실/방1/방2/방3
LIGHTS = [
    ("거실 조명", 1, 0x10, 2),
]

HEATERS = [
    ("거실 난방", 2, 0x10),
    ("방1 난방", 2, 0x01),
    ("방2 난방", 2, 0x02),
    ("방3 난방", 2, 0x03),
    ("방4 난방", 2, 0x04),
    ("방5 난방", 2, 0x05),
]
