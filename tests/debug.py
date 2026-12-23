import sys, time, tempfile, glob, subprocess, traceback
from pathlib import Path
sys.path.insert(0, 'tests')
import boot_test as bt
iso = Path(glob.glob('out/zenos-*.iso')[0]); S = Path('out/screenshots'); S.mkdir(exist_ok=True, parents=True)
real = subprocess.Popen
extra = []
bt.subprocess.Popen = lambda cmd, **k: real(cmd + extra, **k)
def keys(m, *combo):
    m.qmp.call('send-key', keys=[{'type':'qcode','data':k} for k in combo]); time.sleep(0.4)
def g(a, c, t=120):
    code, out = bt.run_in_guest(a, c, t); print(f'$ {c[:150]}\n[{code}] {out}\n', flush=True); return out
def z(a, c): bt.run_in_guest(a, f"su zen -c '{bt.SESSION_ENV} setsid {c} >/tmp/zlog 2>&1 &'")
def part(name, f):
    print('=======', name, flush=True)
    with tempfile.TemporaryDirectory() as w:
        m = None
        try: f(w)
        except Exception: traceback.print_exc(file=sys.stdout)

def main_part(w):
    m = bt.Machine(iso, 'bios', 'cdrom', w)
    try:
        time.sleep(3.5); m.screenshot(S/'d-grub.png')
        a = m.wait_for_agent(200); time.sleep(20)
        g(a, 'free -m; uptime; ps aux | sort -k3 | tail -5; rc-status -a')
        g(a, 'cd /run/live/lower; du -sm lib/firmware/*/ usr/lib/* usr/share/*/ usr/bin | sort -rn | head -60')
        g(a, 'ls -la /usr/share/locale/ru/LC_MESSAGES/xdg-user-dirs.mo; cat /home/zen/.config/user-dirs.locale /home/zen/.config/user-dirs.dirs; tr "\\0" "\\n" < /proc/$(pgrep -x pcmanfm | head -1)/environ | grep -E "LANG|LC_"; cat /etc/xdg/user-dirs.conf | tail -5; mkdir -p /tmp/h; chown zen /tmp/h; su zen -c "HOME=/tmp/h LANG=ru_RU.UTF-8 xdg-user-dirs-update; ls /tmp/h; HOME=/tmp/h LANG=ru_RU.UTF-8 LC_ALL=ru_RU.UTF-8 xdg-user-dirs-update --force; ls /tmp/h; cat /tmp/h/.config/user-dirs.locale"; ldd /usr/bin/xdg-user-dirs-update; which gettext')
        z(a, 'firefox-esr'); time.sleep(5)
        g(a, 'pkill firefox; free -m')
        z(a, 'lxterminal'); time.sleep(4)
        for c in 'zenos': keys(m, c)
        keys(m, 'tab'); time.sleep(1); keys(m, 'ret')
        time.sleep(1); keys(m, 'alt', 'shift'); time.sleep(1)
        for c in 'ghbdtn': keys(m, c)
        time.sleep(1); m.screenshot(S/'d-term.png')
        keys(m, 'meta_l', 'left'); time.sleep(1); z(a, 'mousepad /etc/os-release'); time.sleep(3); keys(m, 'meta_l', 'right'); time.sleep(1); m.screenshot(S/'d-tile.png')
        keys(m, 'print'); time.sleep(2); g(a, 'ls -la /home/zen; which wpctl; su zen -c "XDG_RUNTIME_DIR=/run/user/1000 wpctl status" | head -30')
        keys(m, 'alt', 'shift')
        g(a, f"su zen -c '{bt.SESSION_ENV} openbox --exit'"); time.sleep(6); m.screenshot(S/'d-greeter.png')
        for c in 'zen': keys(m, c)
        keys(m, 'ret'); time.sleep(8); m.screenshot(S/'d-relogin.png')
        keys(m, 'meta_l', 'spc'); time.sleep(3); keys(m, 'up'); m.screenshot(S/'d-menu.png'); keys(m, 'ret')
        try: m.process.wait(60); print('POWEROFF VIA MENU OK')
        except Exception: m.screenshot(S/'d-off.png'); print('POWEROFF VIA MENU FAILED'); g(m.wait_for_agent(20), 'loginctl; tail -30 /var/log/messages')
    finally: m.stop()

def safe_part(w):
    extra[:] = ['-m', '1024']
    m = bt.Machine(iso, 'bios', 'usb', w)
    try:
        time.sleep(3.5); keys(m, 'down'); keys(m, 'ret')
        a = m.wait_for_agent(200); time.sleep(20)
        g(a, 'cat /proc/cmdline; free -m; grep -iE "LoadModule|modeset|fbdev|vesa|EE" /var/log/Xorg.0.log | tail -20'); m.screenshot(S/'d-safe.png')
    finally: m.stop()
part('main', main_part); part('safe', safe_part)
