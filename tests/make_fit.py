"""Synthetische MyWhoosh-achtige FIT (zonder avg_power in de sessie, met temperatuur)."""
from datetime import datetime
from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.record_message import RecordMessage
from fit_tool.profile.messages.session_message import SessionMessage
from fit_tool.profile.profile_type import FileType, Manufacturer, Sport, SubSport


def make_fit(path, start: datetime, minutes=30, power=200, manufacturer=Manufacturer.DEVELOPMENT.value,
             mywhoosh=False, climb=False):
    """mywhoosh=True bootst de echte MyWhoosh-bestanden na: fabrikant 331, product 3570,
    virtuele activiteit, virtuele GPS, geen toestelinfo."""
    if mywhoosh:
        manufacturer = 331
    t0 = int(start.timestamp() * 1000)
    b = FitFileBuilder(auto_define=True)
    fid = FileIdMessage()
    fid.type = FileType.ACTIVITY
    fid.manufacturer = manufacturer
    fid.product = 3570 if mywhoosh else 0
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
        if climb:
            r.altitude = 40 + 60 * (1 - abs((i % 1200) - 600) / 600)  # heuvels van 60 m
        r.distance = i * 8.0
        if mywhoosh:
            r.position_lat = 51.2 + i * 1e-5
            r.position_long = 3.22 + i * 1e-5
        r.temperature = 20
        b.add(r)
    s = SessionMessage()
    s.timestamp = t0 + n * 1000
    s.start_time = t0
    s.total_elapsed_time = n
    s.total_timer_time = n
    s.total_distance = n * 8.0
    s.sport = Sport.CYCLING
    if mywhoosh:
        s.sub_sport = SubSport.VIRTUAL_ACTIVITY
    b.add(s)
    b.build().to_file(str(path))
