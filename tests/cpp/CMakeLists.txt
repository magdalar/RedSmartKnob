# C++ unit tests for RedSmartKnob/include/ (tests/README.md). scripts/test.sh
# configures, builds and runs them:
#
#   cmake -S tests/cpp -B tests/cpp/build && cmake --build tests/cpp/build
#   ctest --test-dir tests/cpp/build --output-on-failure

cmake_minimum_required(VERSION 3.24)
project(red_smart_knob_cpp_tests CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

include(FetchContent)
FetchContent_Declare(
  googletest
  URL https://github.com/google/googletest/releases/download/v1.17.0/googletest-1.17.0.tar.gz
  URL_HASH SHA256=65fab701d9829d38cb77c14acdc431d2108bfdbf8979e40eb8ae567edf10b27c
  DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
# ArduinoJson as ESPHome pins it (esphome/components/json); keep them in step.
FetchContent_Declare(
  ArduinoJson
  URL https://github.com/bblanchon/ArduinoJson/archive/refs/tags/v7.4.3.tar.gz
  URL_HASH SHA256=a2a8a277fc3cd0404499199bf1468682ea3688f354be0eaf6af8648366911257
  DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
FetchContent_MakeAvailable(googletest ArduinoJson)

include(GoogleTest)
enable_testing()

set(INCLUDE_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../../RedSmartKnob/include)

# Each <name>_test.cpp is one test program.
file(GLOB TESTS CONFIGURE_DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/*_test.cpp)
foreach(test ${TESTS})
  get_filename_component(name ${test} NAME_WE)
  add_executable(${name} ${test})
  target_compile_options(${name} PRIVATE -Wall -Wextra -Werror)
  # esphome_stubs/ stands in for the ESPHome headers the helpers include.
  target_include_directories(${name} PRIVATE ${INCLUDE_DIR}
                                             ${CMAKE_CURRENT_SOURCE_DIR}/esphome_stubs)
  target_link_libraries(${name} PRIVATE GTest::gmock GTest::gtest_main ArduinoJson)
  gtest_discover_tests(${name})
endforeach()
