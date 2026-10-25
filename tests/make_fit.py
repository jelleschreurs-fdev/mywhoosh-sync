"""Synthetische MyWhoosh-achtige FIT (zonder avg_power in de sessie, met temperatuur)."""
from datetime import datetime, timezone
from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.record_message import RecordMessage
from fit_tool.profile.messages.session_message import SessionMessage
from fit_tool.profile.profile_type import FileType, Manufacturer, Sport


def make_fit(path, start: datetime, minutes=30, power=200, manufacturer=Manufacturer.DEVELOPMENT.value):
    t0 = int(start.timestamp() * 1000)
    b = FitFileBuilder(auto_define=True)
    fid = FileIdMessage()
    fid.type = FileType.ACTIVITY
    fid.manufacturer = manufacturer
    fid.product = 0
    fid.time_created = t0
    fid.serial_number = 1
    b.add(fid)
    n = minutes * 60
    for i in range(0, n, 1):
        r = RecordMessage()
        r.timestamp = t0 + i * 1000
        if power:
            r.power = max(0, power + (i % 20) - 10)
        r.heart_rate = int(118 + 34 * (i % 900) / 900 + (12 if (i // 240) % 4 == 3 else 0))
        r.cadence = 90
        r.distance = i * 8.0
        r.temperature = 20
        b.add(r)
    s = SessionMessage()
    s.timestamp = t0 + n * 1000
    s.start_time = t0
    s.total_elapsed_time = n
    s.total_timer_time = n
    s.total_distance = n * 8.0
    s.sport = Sport.CYCLING
    b.add(s)
    b.build().to_file(str(path))
