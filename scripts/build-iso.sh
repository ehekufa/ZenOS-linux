#!/bin/sh
# Собирает корневую систему и загрузочный ISO. Запускается в контейнере Alpine.
# Результат: out/zenos-<версия>-x86_64.iso, контрольная сумма и список пакетов.
set -eu

# shellcheck source=build.conf
. ./build.conf

src=$PWD
work=/tmp/zenos
root=$work/rootfs
iso=$work/iso
name=zenos-$ZENOS_VERSION-x86_64
out=$src/out

apk add --quiet --no-cache \
	gcc grub grub-bios grub-efi libx11-dev mtools musl-dev squashfs-tools xorriso
mkdir -p "$root" "$iso/boot/grub" "$iso/zenos"

in_root() {
	chroot "$root" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root "$@"
}

echo "==> glibc: пакет apk"
mkdir "$work/glibc"
tar -C "$work/glibc" -xzf "$out/glibc-$GLIBC_VERSION-x86_64.tar.gz"
cat > "$work/glibc.post-install" <<-'EOF'
	#!/bin/sh
	exec /usr/glibc-compat/sbin/ldconfig
EOF
apk mkpkg \
	--info "name:glibc" \
	--info "version:$GLIBC_VERSION-r0" \
	--info "arch:x86_64" \
	--info "description:GNU C Library, installed next to musl" \
	--info "url:https://www.gnu.org/software/libc/" \
	--info "license:LGPL-2.1-or-later AND GPL-2.0-or-later" \
	--info "depends:bash tzdata !gcompat" \
	--script "post-install:$work/glibc.post-install" \
	--script "post-upgrade:$work/glibc.post-install" \
	--files "$work/glibc" \
	--output "$work/glibc.apk"

echo "==> Установка пакетов"
mkdir -p "$root/etc/apk/keys" "$root/etc/mkinitfs" "$root/proc" "$root/dev"
cp /etc/apk/keys/* "$root/etc/apk/keys/"
for repo in main community; do
	echo "https://dl-cdn.alpinelinux.org/alpine/v$ALPINE_BRANCH/$repo"
done > "$root/etc/apk/repositories"
# Штатный initramfs Alpine не нужен: свой собирается ниже.
echo 'disable_trigger=yes' > "$root/etc/mkinitfs/mkinitfs.conf"
mount -t proc proc "$root/proc"
mount --bind /dev "$root/dev"
trap 'umount "$root/dev" "$root/proc" 2>/dev/null || :' EXIT

# shellcheck disable=SC2046 # список пакетов намеренно разбивается на слова
apk add --root "$root" --initdb --no-cache --allow-untrusted \
	$(sed 's/#.*//' packages.txt) "$work/glibc.apk"
apk list --root "$root" --installed | sort > "$out/$name.packages.txt"

echo "==> Настройка системы"
find "$root/etc" -name '*.apk-new' -delete
cp -R rootfs/. "$root/"
gcc -std=c11 -D_DEFAULT_SOURCE -O2 -Wall -Wextra -Werror \
	-o "$root/usr/bin/zenos-xkb-layout" src/zenos-xkb-layout.c -lX11
ln -s /usr/glibc-compat/bin/zenos-glibc-check "$root/usr/bin/zenos-glibc-check"
chmod 640 "$root/etc/doas.d/zenos.conf"

rm "$root/etc/os-release"
cat > "$root/etc/os-release" <<-EOF
	NAME="ZenOS"
	ID=zenos
	ID_LIKE=alpine
	VERSION_ID=$ZENOS_VERSION
	PRETTY_NAME="ZenOS $ZENOS_VERSION"
	HOME_URL="https://github.com/ehekufa/ZenOS-linux"
EOF
cat > "$root/etc/profile.d/10zenos-locale.sh" <<-EOF
	export LANG=$ZENOS_LANG
EOF
# Службы не читают /etc/profile, поэтому экрану входа язык задаётся отдельно.
echo "export LANG=$ZENOS_LANG" > "$root/etc/conf.d/lightdm"
mkdir -p "$root/etc/X11/xorg.conf.d"
cat > "$root/etc/X11/xorg.conf.d/00-keyboard.conf" <<-EOF
	Section "InputClass"
	    Identifier "keyboard"
	    MatchIsKeyboard "on"
	    Option "XkbLayout" "$ZENOS_XKB_LAYOUTS"
	    Option "XkbOptions" "grp:alt_shift_toggle"
	EndSection
EOF
ln -sf "/usr/share/zoneinfo/$ZENOS_TIMEZONE" "$root/etc/localtime"

# В Alpine нет переводов Firefox, берём официальный языковой пакет той же версии.
if [ -n "$ZENOS_FIREFOX_LANG" ]; then
	firefox=$(sed -n 's/^firefox-esr-\([0-9.]*\)-r.*/\1/p' "$out/$name.packages.txt")
	extensions=$root/usr/lib/firefox-esr/browser/extensions
	mkdir -p "$extensions"
	wget -q -O "$extensions/langpack-$ZENOS_FIREFOX_LANG@firefox.mozilla.org.xpi" \
		"https://releases.mozilla.org/pub/firefox/releases/${firefox}esr/linux-x86_64/xpi/$ZENOS_FIREFOX_LANG.xpi"
fi

# Пользователь live-системы. root закрыт, права администратора дают через doas.
in_root passwd -l root
in_root adduser -D -g ZenOS -s /bin/bash zen
echo 'zen:zen' | in_root chpasswd
for group in wheel audio video input netdev plugdev; do
	in_root addgroup zen "$group"
done

rc_enable() {
	level=$1
	shift
	for service; do
		in_root rc-update add "$service" "$level"
	done
}
rc_enable sysinit devfs dmesg udev udev-trigger udev-settle
rc_enable boot bootmisc cgroups hostname hwclock machine-id modules seedrng sysctl syslog
rc_enable default dbus elogind lightdm local networkmanager polkit udev-postmount
rc_enable shutdown killprocs mount-ro savecache

echo "==> Проверка glibc"
in_root zenos-glibc-check
in_root /usr/glibc-compat/bin/ldd /usr/glibc-compat/bin/zenos-glibc-check

echo "==> Ядро и initramfs"
kernel=$(basename "$root"/lib/modules/*-lts)
cp initramfs/init "$root/tmp/init"
in_root mkinitfs -i /tmp/init -o /tmp/initramfs \
	-F "base ata cdrom mmc nvme scsi squashfs usb virtio" "$kernel"
mv "$root/tmp/initramfs" "$iso/boot/initramfs"
rm "$root/tmp/init"
cp "$root/boot/vmlinuz-lts" "$iso/boot/vmlinuz"
cp "$root/boot/amd-ucode.img" "$root/boot/intel-ucode.img" "$iso/boot/"
chmod 644 "$iso"/boot/*.img "$iso/boot/initramfs" "$iso/boot/vmlinuz"

echo "==> squashfs"
umount "$root/dev" "$root/proc"
trap - EXIT
# Ядро и initramfs лежат на самом ISO, в корневой системе они не нужны.
rm -rf "${root:?}"/boot/* "$root"/var/cache/apk/* "$root/etc/machine-id"
mksquashfs "$root" "$iso/zenos/rootfs.squashfs" \
	-comp zstd -Xcompression-level 19 -b 256K -noappend -no-progress

echo "==> ISO"
sed "s/@VERSION@/$ZENOS_VERSION/g" grub/grub.cfg > "$iso/boot/grub/grub.cfg"
grub-mkrescue --fonts=unicode --locales= --themes= -o "$out/$name.iso" "$iso" -volid ZENOS
(cd "$out" && sha256sum "$name.iso" > "$name.iso.sha256")
chown "$HOST_OWNER" "$out/$name".*
ls -lh "$out/$name.iso"
