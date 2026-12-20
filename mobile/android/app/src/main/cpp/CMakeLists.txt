# The phone's speech recognition: transcribe.cpp (ggml, CPU) running Cohere Transcribe 2 Nano, behind a small JNI layer (NanoStt.kt).
# third_party/transcribe.cpp comes from mobile/tool/fetch_transcribe_cpp.py.
cmake_minimum_required(VERSION 3.22.1)
project(basalt_nano_stt C CXX)

set(TRANSCRIBE_DIR "${CMAKE_CURRENT_LIST_DIR}/../../../../../../third_party/transcribe.cpp" CACHE PATH "transcribe.cpp sources")
if(NOT EXISTS "${TRANSCRIBE_DIR}/CMakeLists.txt")
  message(FATAL_ERROR "transcribe.cpp is not at ${TRANSCRIBE_DIR}: run python mobile/tool/fetch_transcribe_cpp.py")
endif()

set(TRANSCRIBE_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_BUILD_SHARED OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_USE_OPENMP OFF CACHE BOOL "" FORCE)
set(GGML_NATIVE OFF CACHE BOOL "" FORCE)
set(GGML_OPENMP OFF CACHE BOOL "" FORCE)
set(GGML_CPU_ARM_ARCH "armv8.2-a+dotprod+fp16" CACHE STRING "" FORCE)
# the library finds its header through the top-level source directory: here that is this one
include_directories("${TRANSCRIBE_DIR}/include")
add_subdirectory("${TRANSCRIBE_DIR}" transcribe)

add_library(basalt_nano_stt SHARED nano_stt_jni.cpp)
target_link_libraries(basalt_nano_stt PRIVATE transcribe log)
