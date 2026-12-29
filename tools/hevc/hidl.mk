# SPDX-License-Identifier: MIT
# Build the host HIDL header generator using the Android tree and Ubuntu libraries.
H := $(S)/system/tools/hidl
L := $(T)/usr/lib/x86_64-linux-gnu/android
CXXFLAGS := -std=c++20 -O0 -Wno-attributes -I. -I$(H) \
    -I$(H)/host_utils/include/hidl-util -I$(H)/utils/include/hidl-util -I$(H)/hashing/include/hidl-hash \
    -I$(S)/system/core/libutils/include -I$(S)/system/core/libutils/binder/include \
    -I$(S)/system/core/libcutils/include -I$(S)/system/core/libsystem/include \
    -I$(H)/hashing/include -I$(H)/host_utils/include -I$(H)/utils/include \
    -I$(S)/system/libbase/include -I$(S)/system/libhwbinder/include -I$(S)/system/logging/liblog/include \
    -I$(T)/usr/include/jsoncpp -I$(S)/external/fmtlib/include \
    -include cstring -include cstdint -include algorithm -include cassert -include map -include limits
VPATH := $(S)/system/libbase:$(H):$(H)/hashing:$(H)/host_utils:$(H)/utils
FILES := strings.cpp $(notdir $(wildcard $(H)/*.cpp $(H)/hashing/*.cpp $(H)/host_utils/*.cpp $(H)/utils/*.cpp)) \
    hidl-gen_l.cpp hidl-gen_y.cpp

hidl-gen: $(FILES:.cpp=.o)
	$(CXX) -o $@ $^ -L$(L) -Wl,-rpath-link,$(L) -l:libbase.so.0 -l:liblog.so.0 -lcrypto -l:libjsoncpp.so.25
