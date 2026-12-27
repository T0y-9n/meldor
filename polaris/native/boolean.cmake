# SPDX-License-Identifier: GPL-3.0-or-later
# Loaded from the geometry module. Use the Rust host for Windows until the
# Rattle reference compiler supports this ABI directly.
if(WIN32 AND MSVC AND WITH_GMP AND NOT CMAKE_SYSTEM_PROCESSOR MATCHES "ARM64|aarch64")
  option(WITH_POLARIS_BOOLEAN "Use Polaris for verified solid Boolean operations" ON)
  if(WITH_POLARIS_BOOLEAN)
    find_program(POLARIS_RUSTC NAMES rustc REQUIRED)
    set(POLARIS_DIR "${CMAKE_SOURCE_DIR}/polaris")
    set(POLARIS_OUT "${CMAKE_BINARY_DIR}/polaris")
    set(POLARIS_LIBRARY "${POLARIS_OUT}/polaris_boolean.lib")
    set(MELDOR_COMMAND "${POLARIS_OUT}/meldor-command.exe")
    file(GLOB POLARIS_MODULES CONFIGURE_DEPENDS "${POLARIS_DIR}/src/*.rt")
    add_custom_command(
      OUTPUT "${POLARIS_LIBRARY}" "${MELDOR_COMMAND}"
      COMMAND "${PYTHON_EXECUTABLE}" -B "${POLARIS_DIR}/native/build_boolean.py"
              "${POLARIS_OUT}" --rustc "${POLARIS_RUSTC}"
      DEPENDS
        "${POLARIS_DIR}/native/build_boolean.py"
        "${POLARIS_DIR}/native/bridge.rs"
        "${POLARIS_DIR}/native/command_bridge.rs"
        "${POLARIS_DIR}/native/meldor_command.rt"
        "${POLARIS_DIR}/native/stack.rt"
        "${POLARIS_DIR}/native/panel.rt"
        "${POLARIS_DIR}/native/engine.rs"
        ${POLARIS_MODULES}
      COMMENT "Building the Polaris geometry kernel"
      VERBATIM
    )
    add_custom_target(polaris_boolean_kernel DEPENDS "${POLARIS_LIBRARY}" "${MELDOR_COMMAND}")
    if(NOT WITH_PYTHON_MODULE)
      install(PROGRAMS "${MELDOR_COMMAND}" DESTINATION ".")
    endif()
    set_property(SOURCE intern/mesh_merge_verts.cc APPEND PROPERTY
      COMPILE_DEFINITIONS WITH_MELDOR_MERGE_TARGETS)
    set_property(SOURCE intern/mesh_boolean.cc APPEND PROPERTY
      COMPILE_DEFINITIONS WITH_POLARIS_BOOLEAN)
    set_property(SOURCE intern/mesh_boolean.cc APPEND PROPERTY
      OBJECT_DEPENDS "${POLARIS_DIR}/native/polaris_boolean.hh")
    set_property(SOURCE intern/mesh_boolean.cc APPEND PROPERTY
      INCLUDE_DIRECTORIES "${POLARIS_DIR}/native")
  endif()
endif()
