#!/usr/bin/env python3
"""Загружает ISO в QEMU и проверяет, что система дошла до рабочего стола.

Команды внутри системы выполняет qemu-guest-agent, поэтому проверяется именно
тот ISO, который получит пользователь, без отладочных правок.

    tests/boot_test.py out/zenos-0.1.0-x86_64.iso --firmware uefi --media usb
"""

import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OVMF_CODE = "/usr/share/OVMF/OVMF_CODE_4M.fd"
OVMF_VARS = "/usr/share/OVMF/OVMF_VARS_4M.fd"

# (описание, команда). Команда успешна, если код возврата 0. Каждая повторяется
# до --settle секунд: графическая сессия поднимается позже гостевого агента.
CHECKS = [
    ("система называется ZenOS", ". /etc/os-release && test \"$ID\" = zenos"),
    ("корень: overlay поверх squashfs", "grep -q '^overlay / overlay' /proc/mounts && grep -q squashfs /proc/mounts"),
    ("glibc-программы работают", "zenos-glibc-check"),
    ("musl-программы работают", "ldd /bin/busybox | grep -q ld-musl"),
    ("оконный менеджер openbox", "pgrep -u zen -x openbox"),
    ("панель tint2", "pgrep -u zen -x tint2"),
    ("рабочий стол pcmanfm", "pgrep -u zen -x pcmanfm"),
    ("папки пользователя на языке системы",
     ". /etc/profile.d/10zenos-locale.sh; case $LANG in"
     " ru_*) test -d /home/zen/Документы;; *) test -f /home/zen/.config/user-dirs.dirs;; esac"),
    ("значок сети и агент polkit", "pgrep -u zen -x nm-applet && pgrep -u zen -f polkit-gnome-auth"),
    ("индикатор раскладки", "pgrep -u zen -f 'zenos-xkb-layout --watch'"),
    ("звуковой сервер pipewire", "pgrep -u zen -x pipewire && pgrep -u zen -x wireplumber"),
    ("сеть подключена", "nmcli -t -f STATE general | grep -qx connected"),
    ("права администратора через doas", "su zen -c 'doas id -u' | grep -qx 0"),
    ("нет упавших служб", "test -z \"$(rc-status --crashed)\""),
]

FIRMWARE_CHECKS = {
    "bios": ("загрузка через BIOS", "! test -d /sys/firmware/efi"),
    "uefi": ("загрузка через UEFI", "test -d /sys/firmware/efi"),
}

SESSION_ENV = "DISPLAY=:0 XAUTHORITY=/home/zen/.Xauthority LANG=ru_RU.UTF-8 HOME=/home/zen"


class JsonSocket:
    """Построчный JSON-протокол: им пользуются и QMP, и гостевой агент."""

    def __init__(self, path, timeout):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(timeout)
        self.sock.connect(str(path))
        self.buffer = b""

    def send(self, message):
        self.sock.sendall(json.dumps(message).encode() + b"\n")

    def receive(self):
        while b"\n" not in self.buffer:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("соединение закрыто")
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(line.strip(b"\xff") or b"{}")

    def call(self, command, **arguments):
        self.send({"execute": command, "arguments": arguments})
        while True:
            reply = self.receive()
            if "error" in reply:
                raise RuntimeError(f"{command}: {reply['error']}")
            if "return" in reply:
                return reply["return"]

    def close(self):
        self.sock.close()


class Machine:
    def __init__(self, iso, firmware, media, workdir):
        self.workdir = Path(workdir)
        self.log = open(self.workdir / "qemu.log", "wb")
        command = [
            "qemu-system-x86_64", "-machine", "q35,accel=kvm:tcg", "-cpu", "max",
            "-smp", "2", "-m", "2048", "-display", "none", "-vga", "std",
            "-nic", "user,model=virtio-net-pci",
            "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd", "-audiodev", "none,id=snd",
            "-qmp", f"unix:{self.workdir}/qmp.sock,server=on,wait=off",
            "-chardev", f"socket,id=agent,path={self.workdir}/agent.sock,server=on,wait=off",
            "-device", "virtio-serial",
            "-device", "virtserialport,chardev=agent,name=org.qemu.guest_agent.0",
        ]
        if media == "usb":
            command += [
                "-drive", f"if=none,id=stick,format=raw,readonly=on,file={iso}",
                "-device", "qemu-xhci", "-device", "usb-storage,drive=stick",
            ]
        else:
            command += ["-cdrom", str(iso)]
        if firmware == "uefi":
            nvram = self.workdir / "vars.fd"
            shutil.copy(OVMF_VARS, nvram)
            command += [
                "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={OVMF_CODE}",
                "-drive", f"if=pflash,format=raw,unit=1,file={nvram}",
            ]
        self.process = subprocess.Popen(command, stdout=self.log, stderr=self.log)
        self.qmp = self._open_qmp()

    def _open_qmp(self):
        deadline = time.monotonic() + 30
        while True:
            try:
                qmp = JsonSocket(self.workdir / "qmp.sock", timeout=30)
                break
            except OSError:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    log = (self.workdir / "qemu.log").read_text(errors="replace")
                    raise RuntimeError(f"QEMU не запустился:\n{log}") from None
                time.sleep(0.2)
        qmp.receive()  # приветствие
        qmp.call("qmp_capabilities")
        return qmp

    def screenshot(self, path):
        self.qmp.call("screendump", filename=str(Path(path).resolve()), format="png")

    def wait_for_agent(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("QEMU завершился раньше времени")
            try:
                agent = JsonSocket(self.workdir / "agent.sock", timeout=3)
            except OSError:
                time.sleep(1)
                continue
            try:
                # Отвечает только на последний запрос: сбрасывает накопившееся.
                token = time.monotonic_ns()
                agent.send({"execute": "guest-sync", "arguments": {"id": token}})
                while agent.receive().get("return") != token:
                    pass
                agent.sock.settimeout(30)
                return agent
            except (OSError, ValueError):
                agent.close()
                time.sleep(1)
        raise TimeoutError(f"система не загрузилась за {timeout} с")

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.log.close()


def run_in_guest(agent, command, timeout=60):
    pid = agent.call("guest-exec", path="/bin/sh", arg=["-c", command], **{"capture-output": True})["pid"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = agent.call("guest-exec-status", pid=pid)
        if status["exited"]:
            output = b"".join(base64.b64decode(status.get(k, "")) for k in ("out-data", "err-data"))
            return status.get("exitcode", -1), output.decode(errors="replace").strip()
        time.sleep(0.5)
    return -1, f"не завершилась за {timeout} с"


def run_checks(agent, checks, settle):
    failed = 0
    deadline = time.monotonic() + settle
    for name, command in checks:
        while True:
            code, output = run_in_guest(agent, command)
            if code == 0 or time.monotonic() > deadline:
                break
            time.sleep(2)
        print(f"[{'ok' if code == 0 else 'FAIL'}] {name}", flush=True)
        if code != 0:
            failed += 1
            print("    " + (output or f"код возврата {code}").replace("\n", "\n    "), flush=True)
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--firmware", choices=["bios", "uefi"], default="bios")
    parser.add_argument("--media", choices=["cdrom", "usb"], default="cdrom", help="как подключить ISO к машине")
    parser.add_argument("--screenshots", type=Path, default=Path("out/screenshots"))
    parser.add_argument("--boot-timeout", type=int, default=300)
    parser.add_argument("--settle", type=int, default=60)
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)

    def shot(stage):
        return args.screenshots / f"{args.firmware}-{stage}.png"

    with tempfile.TemporaryDirectory() as workdir:
        machine = Machine(args.iso, args.firmware, args.media, workdir)
        try:
            started = time.monotonic()
            try:
                agent = machine.wait_for_agent(args.boot_timeout)
            except (TimeoutError, RuntimeError):
                if machine.process.poll() is None:
                    machine.screenshot(shot("failure"))
                raise
            print(f"Загрузка ({args.firmware}, {args.media}): {time.monotonic() - started:.0f} с", flush=True)

            failed = run_checks(agent, [FIRMWARE_CHECKS[args.firmware], *CHECKS], args.settle)
            time.sleep(5)
            machine.screenshot(shot("desktop"))

            run_in_guest(agent, f"su zen -c '{SESSION_ENV} setsid pcmanfm /usr/share >/dev/null 2>&1 &'")
            run_in_guest(agent, f"su zen -c '{SESSION_ENV} setsid jgmenu_run >/dev/null 2>&1 &'")
            time.sleep(6)
            machine.screenshot(shot("apps"))

            agent.send({"execute": "guest-exec", "arguments": {"path": "/sbin/poweroff"}})
            try:
                machine.process.wait(timeout=90)
                print("[ok] система выключается сама", flush=True)
            except subprocess.TimeoutExpired:
                machine.screenshot(shot("poweroff"))
                print("[FAIL] система не выключилась за 90 с", flush=True)
                failed += 1
        finally:
            machine.stop()

    print("Все проверки пройдены" if not failed else f"Не пройдено проверок: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main())
