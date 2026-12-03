"""Sorgt dafür, dass die Apps mit der Zentrale enden, egal wie die Zentrale endet.

Normal (Strg+C, „Zentrale beenden“, Fenster schließen am Mac/unter Linux)
stoppt die Zentrale ihre Apps selbst. Für alles andere gibt es eine zweite
Sicherung, die auch greift, wenn die Zentrale abstürzt oder hart beendet wird:

- Windows: Ein „Job-Objekt“ mit KILL_ON_JOB_CLOSE. Jede gestartete App kommt
  hinein, ihre Unterprozesse auch. Endet die Zentrale, schließt Windows den
  Job und beendet alles darin. So auch beim Schließen des Konsolenfensters.
- Mac und Linux: Ein kleiner Wächter-Prozess (waechter.py) hängt an einer
  Leitung zur Zentrale. Reißt sie ab, weil die Zentrale weg ist, stoppt der
  Wächter alle Apps aus logs/laufende-apps.json.
"""

import os
import subprocess
import sys

WINDOWS = sys.platform.startswith("win")


class Mitbeenden:
    def __init__(self):
        self.job = None
        self.waechter = None

    def einrichten(self, liste_pfad):
        if WINDOWS:
            self.job = _job_anlegen()
        else:
            self.waechter = _waechter_starten(liste_pfad)
        return self

    @property
    def aktiv(self):
        return bool(self.job or (self.waechter and self.waechter.poll() is None))

    def aufnehmen(self, pid):
        """Eine gestartete App an den Job binden (nur Windows nötig)."""
        if not (WINDOWS and self.job):
            return
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        griff = kernel.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
        if griff:
            kernel.AssignProcessToJobObject(self.job, griff)
            kernel.CloseHandle(griff)

    def beenden(self):
        """Beim normalen Ende: Wächter sauber verabschieden."""
        if self.waechter and self.waechter.poll() is None:
            try:
                self.waechter.stdin.close()
                self.waechter.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                pass


def _job_anlegen():
    try:
        import ctypes
        from ctypes import wintypes

        class EINFACH(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class ERWEITERT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", EINFACH), ("IoInfo", IO),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel = ctypes.windll.kernel32
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return None
        info = ERWEITERT()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None  # 9 = JobObjectExtendedLimitInformation
        return job
    except (OSError, AttributeError, ValueError):
        return None


def _waechter_starten(liste_pfad):
    skript = os.path.join(os.path.dirname(os.path.abspath(__file__)), "waechter.py")
    try:
        # Eigene Sitzung: Strg+C oder ein geschlossenes Terminal treffen ihn nicht vorher
        return subprocess.Popen([sys.executable, skript, liste_pfad], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError:
        return None
