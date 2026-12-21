cmake_minimum_required(VERSION 3.18)
project(ygo_goat_core LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

set(YGOPRO_CORE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/assets/ygopro-core")
set(YGOPRO_LUA_DIR "${YGOPRO_CORE_DIR}/lua")
set(YGOPRO_LUA_SRC_DIR "${YGOPRO_LUA_DIR}/src")

if(NOT EXISTS "${YGOPRO_CORE_DIR}/ocgapi.h")
    message(FATAL_ERROR "ygopro-core not found at ${YGOPRO_CORE_DIR}. Run core/scripts/fetch_goat_assets.py first.")
endif()
if(NOT EXISTS "${YGOPRO_LUA_SRC_DIR}/lua.h")
    message(FATAL_ERROR "Bundled Lua 5.4.7 submodule not found at ${YGOPRO_LUA_SRC_DIR}. Clone ygopro-core with --recurse-submodules.")
endif()

# ---------------------------------------------------------------------------
# 1. Bundled Lua 5.4.7 static library (mirrors ygopro-core/lua/premake5.lua)
#    Compiled as C++ with -include luaconf-customize.h and -fPIC.
# ---------------------------------------------------------------------------
file(GLOB YGOPRO_LUA_SOURCES CONFIGURE_DEPENDS "${YGOPRO_LUA_SRC_DIR}/*.c")
set(YGOPRO_LUA_EXCLUDED
    "${YGOPRO_LUA_SRC_DIR}/lbitlib.c"
    "${YGOPRO_LUA_SRC_DIR}/lcorolib.c"
    "${YGOPRO_LUA_SRC_DIR}/ldblib.c"
    "${YGOPRO_LUA_SRC_DIR}/linit.c"
    "${YGOPRO_LUA_SRC_DIR}/loadlib.c"
    "${YGOPRO_LUA_SRC_DIR}/loslib.c"
    "${YGOPRO_LUA_SRC_DIR}/ltests.c"
    "${YGOPRO_LUA_SRC_DIR}/lua.c"
    "${YGOPRO_LUA_SRC_DIR}/luac.c"
    "${YGOPRO_LUA_SRC_DIR}/lutf8lib.c"
    "${YGOPRO_LUA_SRC_DIR}/onelua.c"
)
list(REMOVE_ITEM YGOPRO_LUA_SOURCES ${YGOPRO_LUA_EXCLUDED})
set_source_files_properties(${YGOPRO_LUA_SOURCES} PROPERTIES LANGUAGE CXX)

add_library(ygopro_lua STATIC ${YGOPRO_LUA_SOURCES})
target_include_directories(ygopro_lua PUBLIC "${YGOPRO_LUA_SRC_DIR}" "${YGOPRO_LUA_DIR}")
if(MSVC)
    target_compile_options(ygopro_lua PRIVATE /FI"${YGOPRO_LUA_DIR}/luaconf-customize.h")
else()
    target_compile_options(ygopro_lua PRIVATE -include "${YGOPRO_LUA_DIR}/luaconf-customize.h" -w)
endif()

# ---------------------------------------------------------------------------
# 2. edo9300/ygopro-core v11.0 static library (mirrors premake5.lua)
# ---------------------------------------------------------------------------
set(OCGCORE_SOURCES
    "${YGOPRO_CORE_DIR}/card.cpp"
    "${YGOPRO_CORE_DIR}/duel.cpp"
    "${YGOPRO_CORE_DIR}/effect.cpp"
    "${YGOPRO_CORE_DIR}/field.cpp"
    "${YGOPRO_CORE_DIR}/group.cpp"
    "${YGOPRO_CORE_DIR}/interpreter.cpp"
    "${YGOPRO_CORE_DIR}/libcard.cpp"
    "${YGOPRO_CORE_DIR}/libdebug.cpp"
    "${YGOPRO_CORE_DIR}/libduel.cpp"
    "${YGOPRO_CORE_DIR}/libeffect.cpp"
    "${YGOPRO_CORE_DIR}/libgroup.cpp"
    "${YGOPRO_CORE_DIR}/ocgapi.cpp"
    "${YGOPRO_CORE_DIR}/operations.cpp"
    "${YGOPRO_CORE_DIR}/playerop.cpp"
    "${YGOPRO_CORE_DIR}/processor.cpp"
    "${YGOPRO_CORE_DIR}/processor_visit.cpp"
    "${YGOPRO_CORE_DIR}/scriptlib.cpp"
)

add_library(ocgcore STATIC ${OCGCORE_SOURCES})
target_include_directories(ocgcore PUBLIC "${YGOPRO_CORE_DIR}")
target_link_libraries(ocgcore PUBLIC ygopro_lua)
if(NOT MSVC)
    target_compile_options(ocgcore PRIVATE -fno-rtti -Wno-unused-parameter -Wno-sign-compare -Wno-missing-field-initializers)
endif()

# ---------------------------------------------------------------------------
# 3. pybind11 C++17 Harness Extension (_ygo_goat_core)
# ---------------------------------------------------------------------------
option(YGO_GOAT_BUILD_PYBIND "Build the _ygo_goat_core pybind11 Python extension" ON)

if(YGO_GOAT_BUILD_PYBIND)
    find_package(Python3 COMPONENTS Interpreter Development.Module REQUIRED)
    if(NOT DEFINED pybind11_DIR)
        execute_process(
            COMMAND "${Python3_EXECUTABLE}" -m pybind11 --cmakedir
            OUTPUT_VARIABLE PYBIND11_CMAKE_DIR
            OUTPUT_STRIP_TRAILING_WHITESPACE
            RESULT_VARIABLE PYBIND11_RC
        )
        if(PYBIND11_RC EQUAL 0 AND EXISTS "${PYBIND11_CMAKE_DIR}")
            set(pybind11_DIR "${PYBIND11_CMAKE_DIR}")
        endif()
    endif()
    find_package(pybind11 CONFIG REQUIRED)

    pybind11_add_module(_ygo_goat_core MODULE
        "${CMAKE_CURRENT_SOURCE_DIR}/cpp/asset_store.cpp"
        "${CMAKE_CURRENT_SOURCE_DIR}/cpp/duel_harness.cpp"
        "${CMAKE_CURRENT_SOURCE_DIR}/cpp/pybind_module.cpp"
    )
    target_include_directories(_ygo_goat_core PRIVATE
        "${CMAKE_CURRENT_SOURCE_DIR}/include"
        "${CMAKE_CURRENT_SOURCE_DIR}/cpp"
        "${YGOPRO_CORE_DIR}"
    )
    target_link_libraries(_ygo_goat_core PRIVATE ocgcore)
    if(NOT MSVC)
        target_compile_options(_ygo_goat_core PRIVATE -Wall -Wextra -Wno-unused-parameter)
    endif()
    set_target_properties(_ygo_goat_core PROPERTIES
        LIBRARY_OUTPUT_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/src/ygo_goat_core"
    )
endif()
