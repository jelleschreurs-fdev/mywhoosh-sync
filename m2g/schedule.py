"""Geplande taak voor `mywhoosh-sync auto`.

Windows: Taakplanner-taak met vaste tijden, bij aanmelden en na het ontwaken uit slaapstand.
De taak start in de map waar je `mywhoosh-sync schedule` uitvoert, zodat je .env daar gelezen wordt.
Gemiste tijden worden ingehaald zodra de pc weer aanstaat, ook op batterij.
Andere systemen: een cron-regel om zelf toe te voegen.
"""
import subprocess
import sys
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from . import paths

TASK_NAME = "mywhoosh-sync"


def _python():
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")  # zonder zwart venster
    return str(w if w.exists() else exe)


def task_xml(times=("12:00", "21:30")):
    start_day = date.today().isoformat()
    cal = "".join(f"""
    <CalendarTrigger>
      <StartBoundary>{start_day}T{t.strip()}:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>""" for t in times)
    wake = ("&lt;QueryList&gt;&lt;Query Id=\"0\" Path=\"System\"&gt;&lt;Select Path=\"System\"&gt;"
            "*[System[Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1]]"
            "&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>MyWhoosh-ritten ophalen en zonder dubbels naar Garmin Connect uploaden.</Description>
  </RegistrationInfo>
  <Triggers>{cal}
    <LogonTrigger><Enabled>true</Enabled><Delay>PT2M</Delay></LogonTrigger>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>{wake}</Subscription>
      <Delay>PT2M</Delay>
    </EventTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(_python())}</Command>
      <Arguments>-m m2g auto</Arguments>
      <WorkingDirectory>{escape(str(Path.cwd()))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def cron_line(times=("12:00", "21:30")):
    lines = [f"{int(t.split(':')[1])} {int(t.split(':')[0])} * * * cd {Path.cwd()} && {sys.executable} -m m2g auto"
             for t in times]
    lines.append(f"@reboot sleep 120 && cd {Path.cwd()} && {sys.executable} -m m2g auto")
    return "\n".join(lines)


def install(times=("12:00", "21:30")):
    paths.ensure_dirs()
    if sys.platform != "win32":
        return ("Automatisch installeren kan alleen op Windows. Voeg deze regels toe met `crontab -e`:\n\n"
                + cron_line(times))
    xml_path = paths.HOME / "task.xml"
    xml_path.write_text(task_xml(times), encoding="utf-16")
    r = subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return f"Taak aanmaken mislukt: {(r.stderr or r.stdout).strip()}"
    return (f"Geplande taak '{TASK_NAME}' staat erop: dagelijks om {', '.join(times)}, bij aanmelden en "
            f"na de slaapstand. Gemiste tijden worden ingehaald. Log: {paths.LOG}")


def remove():
    if sys.platform != "win32":
        return "Verwijder de mywhoosh-sync-regels met `crontab -e`."
    r = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
    return "Geplande taak verwijderd." if r.returncode == 0 else (r.stderr or r.stdout).strip()
