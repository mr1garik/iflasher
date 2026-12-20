#!/usr/bin/env bash
# Сборка idevicerestore и irecovery со всеми зависимостями libimobiledevice.
# Windows: запускать в оболочке MSYS2 MINGW64. macOS: Intel или Apple Silicon (ARCH=x86_64|arm64,
# по умолчанию архитектура раннера); нужны autoconf/automake/libtool/pkg-config/cmake.
# Использование: packaging/build-tools.sh <папка для готовых утилит>
set -euo pipefail

OUT="$(mkdir -p "${1:?укажите папку для готовых утилит}" && cd "$1" && pwd)"
ROOT="$(pwd)"
PREFIX="${PREFIX:-$ROOT/.tools/prefix}"
SRC="${SRC:-$ROOT/.tools/src}"
mkdir -p "$PREFIX" "$SRC"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
export PATH="$PREFIX/bin:$PATH"

# Архитектура сборки на macOS: x86_64 (Intel) или arm64 (Apple Silicon, M1+).
# По умолчанию — архитектура текущего раннера; можно переопределить ARCH=arm64.
ARCH="${ARCH:-$(uname -m)}"

OS="$(uname -s)"
if [ "$OS" = "Darwin" ]; then
  # Статическая сборка, чтобы утилиты не зависели от Homebrew. Минимальная версия macOS
  # зависит от архитектуры: Intel — 10.13, Apple Silicon — 11.0.
  if [ "$ARCH" = "arm64" ]; then
    DEP_DEFAULT="11.0"; OPENSSL_TARGET="darwin64-arm64-cc"
  else
    DEP_DEFAULT="10.13"; OPENSSL_TARGET="darwin64-x86_64-cc"
  fi
  export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-$DEP_DEFAULT}"
  export CFLAGS="-arch $ARCH -mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET ${CFLAGS:-}"
  export LDFLAGS="-arch $ARCH -mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET ${LDFLAGS:-}"
  export PKG_CONFIG="pkg-config --static"
  JOBS="$(sysctl -n hw.ncpu)"
  LINK_FLAGS=(--enable-static --disable-shared)
else
  JOBS="$(nproc)"
  LINK_FLAGS=(--disable-static)
fi

OPENSSL_VERSION="3.0.15"
LIBZIP_VERSION="1.11.2"

fetch() { # url dir
  [ -d "$2" ] && return
  mkdir -p "$2"
  curl -fsSL --retry 5 "$1" | tar -xz -C "$2" --strip-components=1
}

# Сборка libzip из исходников (cmake). Нужна и на macOS, и на Windows:
# в MSYS2 готовый пакет mingw-w64-x86_64-libzip бывает недоступен, поэтому не зависим от него.
build_libzip() {
  fetch "https://github.com/nih-at/libzip/releases/download/v$LIBZIP_VERSION/libzip-$LIBZIP_VERSION.tar.gz" "$SRC/libzip"
  local extra=()
  if [ "$OS" = "Darwin" ]; then
    # macOS: статически, под нужную версию и архитектуру.
    extra=(-DBUILD_SHARED_LIBS=OFF -DCMAKE_OSX_DEPLOYMENT_TARGET="$MACOSX_DEPLOYMENT_TARGET"
           -DCMAKE_OSX_ARCHITECTURES="$ARCH")
  else
    # Windows (MINGW64): как раньше с пакетом — динамически (libzip.dll докопируется по ldd).
    extra=(-DBUILD_SHARED_LIBS=ON -G Ninja)
  fi
  cmake -S "$SRC/libzip" -B "$SRC/libzip/build" -DCMAKE_INSTALL_PREFIX="$PREFIX" -DCMAKE_INSTALL_LIBDIR=lib \
    -DCMAKE_BUILD_TYPE=Release \
    -DENABLE_BZIP2=OFF -DENABLE_LZMA=OFF -DENABLE_ZSTD=OFF -DENABLE_OPENSSL=OFF \
    -DENABLE_GNUTLS=OFF -DENABLE_MBEDTLS=OFF -DBUILD_TOOLS=OFF -DBUILD_REGRESS=OFF -DBUILD_OSSFUZZ=OFF \
    -DBUILD_EXAMPLES=OFF -DBUILD_DOC=OFF "${extra[@]}"
  cmake --build "$SRC/libzip/build" -j"$JOBS" && cmake --install "$SRC/libzip/build"
}

build_macos_deps() {
  fetch "https://github.com/openssl/openssl/releases/download/openssl-$OPENSSL_VERSION/openssl-$OPENSSL_VERSION.tar.gz" "$SRC/openssl"
  (cd "$SRC/openssl" && ./Configure "$OPENSSL_TARGET" no-shared no-tests --prefix="$PREFIX" --libdir=lib \
     && make -j"$JOBS" && make install_sw)
  build_libzip
  mkdir -p "$PREFIX/lib/pkgconfig"
  printf 'Name: libcurl\nDescription: system libcurl\nVersion: 7.64.1\nLibs: -lcurl\nCflags:\n' > "$PREFIX/lib/pkgconfig/libcurl.pc"
  printf 'Name: zlib\nDescription: system zlib\nVersion: 1.2.11\nLibs: -lz\nCflags:\n' > "$PREFIX/lib/pkgconfig/zlib.pc"
}

build() { # имя репозитория libimobiledevice, доп. флаги configure
  local name="$1"; shift
  [ -d "$SRC/$name" ] || git clone --depth 1 "https://github.com/libimobiledevice/$name.git" "$SRC/$name"
  (cd "$SRC/$name" && ./autogen.sh --prefix="$PREFIX" "${LINK_FLAGS[@]}" "$@" && make -j"$JOBS" && make install)
}

if [ "$OS" = "Darwin" ]; then
  build_macos_deps
else
  build_libzip   # Windows: libzip из исходников (пакета MSYS2 может не быть)
fi

build libplist --without-cython
build libimobiledevice-glue
build libusbmuxd
build libtatsu
build libimobiledevice --without-cython
build libirecovery
build idevicerestore

EXT=""
case "$OS" in MINGW*|MSYS*) EXT=".exe";; esac
for tool in idevicerestore irecovery; do
  cp "$PREFIX/bin/$tool$EXT" "$OUT/"
done

if [ -n "$EXT" ]; then
  for exe in "$OUT"/*.exe; do
    ldd "$exe" | awk '{print $3}' | grep -viE '^/c/windows|^$|not' || true
  done | sort -u | while read -r dll; do cp -n "$dll" "$OUT/"; done
elif [ "$OS" = "Darwin" ]; then
  for tool in idevicerestore irecovery; do
    otool -L "$OUT/$tool"
    if otool -L "$OUT/$tool" | tail -n +2 | grep -vE '^\s*(/usr/lib/|/System/Library/)'; then
      echo "ОШИБКА: $tool зависит от нестандартной библиотеки" >&2; exit 1
    fi
  done
fi

"$OUT/idevicerestore$EXT" --version
echo "Готово: $OUT"
ls -la "$OUT"
