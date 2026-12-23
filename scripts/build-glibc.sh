#!/bin/sh
# Собирает glibc с префиксом /usr/glibc-compat. Запускается в контейнере Debian
# (glibc нельзя собрать компилятором, нацеленным на musl).
# Результат: out/glibc-<версия>-x86_64.tar.gz
set -eu

# shellcheck source=build.conf
. ./build.conf

prefix=/usr/glibc-compat
work=/tmp/glibc
stage=$work/stage
src=$work/glibc-$GLIBC_VERSION
tarball=glibc-$GLIBC_VERSION.tar.xz

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
	bison ca-certificates curl g++ gawk gcc make python3 xz-utils >/dev/null

mkdir -p "$work/build" "$stage"
cd "$work"
curl -fsSL --retry 5 --retry-all-errors -o "$tarball" "https://ftpmirror.gnu.org/glibc/$tarball" ||
	curl -fsSL --retry 5 --retry-all-errors -o "$tarball" "https://ftp.gnu.org/gnu/glibc/$tarball"
echo "$GLIBC_SHA256  $tarball" | sha256sum -c -
tar -xf "$tarball"

cd build
# Без этого 64-битные библиотеки уехали бы в lib64.
printf 'slibdir=%s/lib\nrtlddir=%s/lib\n' "$prefix" "$prefix" > configparms
"$src/configure" \
	--prefix="$prefix" \
	--libdir="$prefix/lib" \
	--libexecdir="$prefix/lib" \
	--enable-bind-now \
	--enable-stack-protector=strong \
	--disable-build-nscd \
	--disable-nscd \
	--disable-profile \
	--disable-timezone-tools \
	--disable-werror
make -j"$(nproc)"
make install DESTDIR="$stage"

mkdir -p "$stage$prefix/lib/locale"
for locale in C en_US ru_RU; do
	I18NPATH="$src/localedata" ./testrun.sh ./locale/localedef \
		--prefix="$stage" -i "$locale" -f UTF-8 "$locale.UTF-8"
done

# Рантайм C++ для готовых программ, собранных под обычные дистрибутивы.
for lib in libgcc_s.so.1 libstdc++.so.6; do
	cp -L "$(gcc -print-file-name=$lib)" "$stage$prefix/lib/$lib"
done

# Для запуска программ не нужны заголовки, статические библиотеки и переводы.
cd "$stage$prefix"
rm -rf include var share/i18n share/info share/locale
find lib -maxdepth 1 \( -name '*.a' -o -name '*.o' \) -delete
find bin lib sbin -type f -exec sh -c '
	for f; do
		case "$(head -c4 "$f" | od -An -c | tr -d " ")" in
			177ELF) strip --strip-unneeded "$f" ;;
		esac
	done' sh {} +

# ldd ищет загрузчик в lib64, а он из-за slibdir выше лежит в lib.
sed -i "s|^RTLDLIST=.*|RTLDLIST=$prefix/lib/ld-linux-x86-64.so.2|" bin/ldd

# Загрузчик лежит по пути, который прописан во всех программах для glibc.
mkdir -p "$stage/lib64" "$stage$prefix/etc" "$stage$prefix/share"
ln -s "$prefix/lib/ld-linux-x86-64.so.2" "$stage/lib64/ld-linux-x86-64.so.2"
ln -sfn /usr/share/zoneinfo "$stage$prefix/share/zoneinfo"
ln -sf /etc/localtime "$stage$prefix/etc/localtime"
echo "$prefix/lib" > "$stage$prefix/etc/ld.so.conf"

# Проверочная программа собирается обычным компилятором Debian, то есть ведёт
# себя как любой посторонний бинарник под glibc.
g++ -std=c++20 -O2 -Wall -Wextra -Werror -pthread \
	-o "$stage$prefix/bin/zenos-glibc-check" /src/glibc/zenos-glibc-check.cpp

out=/src/out/glibc-$GLIBC_VERSION-x86_64.tar.gz
tar -C "$stage" --owner=0 --group=0 -czf "$out.tmp" .
chown "$HOST_OWNER" "$out.tmp"
mv "$out.tmp" "$out"
