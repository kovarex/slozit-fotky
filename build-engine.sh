#!/bin/bash
# Builds the focus-stack engine with OpenCV linked in statically, so that system
# updates of OpenCV can never break it. The result goes to ./engine/focus-stack.
# Needs: base-devel, cmake, git, nasm (without nasm JPEG loading is slower).
# Usage: build-engine.sh [WORK_DIR]. Sources already in WORK_DIR (ocv/, focus-stack/)
# are used as they are; the Arch package hands them over this way.
set -euo pipefail
OPENCV_TAG=4.14.0
FOCUS_STACK_COMMIT=0cd289e
here=$(cd "$(dirname "$0")" && pwd)
work=${1:-$(mktemp -d)}
export PATH=/usr/bin:/usr/bin/core_perl:$PATH   # system tools, not mise
cd "$work"

[ -d ocv ] || git clone -q --depth 1 -b $OPENCV_TAG https://github.com/opencv/opencv.git ocv
if [ ! -d ocvi ]; then
  off=(WEBP OPENEXR OPENJPEG JASPER FFMPEG GSTREAMER GTK QT LAPACK PROTOBUF TBB VA AVIF JPEGXL)
  cmake -S ocv -B ocvb -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
    -DBUILD_LIST=core,imgproc,imgcodecs,photo,video -DCMAKE_INSTALL_PREFIX="$work/ocvi" \
    -DBUILD_ZLIB=ON -DBUILD_JPEG=ON -DBUILD_PNG=ON -DBUILD_TIFF=ON $(printf -- "-DWITH_%s=OFF " "${off[@]}") \
    -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_opencv_apps=OFF
  cmake --build ocvb -j"$(nproc)" --target install
fi

[ -d focus-stack ] || git clone -q https://github.com/PetteriAimonen/focus-stack.git
cd focus-stack
git checkout -qf $FOCUS_STACK_COMMIT
git clean -qfdx
git apply "$here/engine-exit-on-failure.patch"
git apply "$here/engine-local-alignment.patch"
make clean
i=$work/ocvi
PKG_CONFIG_PATH= make -j"$(nproc)" build/focus-stack \
  CXXFLAGS="-O2 -std=c++17 -I$i/include/opencv4 -DGIT_VERSION='\"$FOCUS_STACK_COMMIT\"'" \
  LDFLAGS="-static-libstdc++ -static-libgcc -L$i/lib -L$i/lib/opencv4/3rdparty \
    -lopencv_video -lopencv_imgcodecs -lopencv_photo -lopencv_imgproc -lopencv_core \
    -littnotify -llibjpeg-turbo -llibpng -llibtiff -lzlib -lipphal -lippiw -lippicv -ldl -lpthread -lm"
mkdir -p "$here/engine"
install -s -m755 build/focus-stack "$here/engine/focus-stack"
install -m644 LICENSE* "$here/engine/" 2>/dev/null || true
"$here/engine/focus-stack" --version
