#!/bin/sh
# Сборка ZenOS в контейнерах. Нужен только docker.
#
#   ./build.sh          собрать всё: out/zenos-<версия>-x86_64.iso
#   ./build.sh glibc    только glibc (пропускается, если архив уже собран)
#   ./build.sh iso      только ISO (нужен готовый архив glibc)
set -eu

cd "$(dirname "$0")"
# shellcheck source=build.conf
. ./build.conf

glibc_tar=out/glibc-$GLIBC_VERSION-x86_64.tar.gz

in_container() {
	docker run --rm -v "$PWD:/src" -w /src -e HOST_OWNER="$(id -u):$(id -g)" "$@"
}

build_glibc() {
	if [ -f "$glibc_tar" ]; then
		echo "==> $glibc_tar уже собран"
		return
	fi
	in_container debian:trixie-slim sh scripts/build-glibc.sh
}

build_iso() {
	if [ ! -f "$glibc_tar" ]; then
		echo "Нет $glibc_tar: сначала запустите ./build.sh glibc" >&2
		exit 1
	fi
	# --privileged: chroot-скриптам пакетов нужны смонтированные /proc и /dev.
	in_container --privileged "alpine:$ALPINE_BRANCH" sh scripts/build-iso.sh
}

mkdir -p out
case "${1:-all}" in
	glibc) build_glibc ;;
	iso) build_iso ;;
	all) build_glibc; build_iso ;;
	*) sed -n '2,6s/^# \{0,1\}//p' "$0" >&2; exit 2 ;;
esac
