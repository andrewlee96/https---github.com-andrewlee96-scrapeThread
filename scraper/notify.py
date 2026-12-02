"""Notifikasi macOS (modul "pinggir"): tanda bahaya, run selesai, run gagal.

Memakai `osascript` bawaan macOS. Teks dikirim sebagai argumen (`argv`), bukan
disisipkan ke dalam skrip, jadi tanda kutip di pesan tidak bisa merusak perintah.
Notifikasi yang gagal hanya dicatat di log: tidak boleh menggagalkan run.
"""

import logging
import subprocess
import sys

APP_TITLE = "Threads Scraper"
DANGER_SOUND = "Basso"
TIMEOUT_SECONDS = 10
log = logging.getLogger("scraper.notify")


def notification_command(title: str, message: str, sound: str | None = None) -> tuple[str, ...]:
    """Fungsi murni: perintah osascript untuk satu notifikasi."""
    display = "display notification (item 2 of argv) with title (item 1 of argv)"
    if sound:
        display += " sound name (item 3 of argv)"
    script = ("on run argv", display, "end run")
    args = ["osascript"]
    for line in script:
        args += ["-e", line]
    return (*args, title, message, *((sound,) if sound else ()))


def notify(message: str, *, danger: bool = False, title: str = APP_TITLE) -> bool:
    """Tampilkan notifikasi. True jika berhasil; gagal -> peringatan di log saja."""
    if sys.platform != "darwin":
        log.warning("Notifikasi hanya tersedia di macOS. Pesan: %s", message)
        return False
    command = notification_command(title, message, DANGER_SOUND if danger else None)
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        log.warning("Notifikasi gagal dikirim (%s). Pesan: %s", error, message)
        return False
    if result.returncode != 0:
        log.warning("Notifikasi gagal dikirim (%s). Pesan: %s", result.stderr.strip(), message)
        return False
    return True
