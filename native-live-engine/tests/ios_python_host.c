/* SPDX-License-Identifier: AGPL-3.0-or-later
 * Minimal CPython host for the Simulator check. It uses the same isolated
 * configuration as ios-unified/native/IdolyEmbeddedServer.m: no environment, no
 * Python signal handlers, and .fwork modules found next to the executable.
 * Usage: ios_python_host APP_DIRECTORY SCRIPT [ARGUMENT...]
 */
#include <Python.h>
#include <stdio.h>

static void stop(PyStatus status) {
    if (PyStatus_Exception(status)) Py_ExitStatusException(status);
}

int main(int argc, char **argv) {
    static const char *const folders[] = {"LocalServer/python", "python-stdlib", "python-stdlib/lib-dynload"};
    PyConfig config;
    char executable[4096];
    if (argc < 3 || snprintf(executable, sizeof executable, "%s/ios_python_host", argv[1]) >= (int)sizeof executable)
        return 64;
    PyConfig_InitIsolatedConfig(&config);
    config.install_signal_handlers = 0;
    config.use_environment = 0;
    config.site_import = 0;
    config.write_bytecode = 0;
    config.parse_argv = 0;
    config.module_search_paths_set = 1;
    stop(PyConfig_SetBytesString(&config, &config.program_name, executable));
    stop(PyConfig_SetBytesString(&config, &config.executable, executable));
    stop(PyConfig_SetBytesString(&config, &config.base_executable, executable));
    stop(PyConfig_SetBytesString(&config, &config.run_filename, argv[2]));
    stop(PyConfig_SetBytesArgv(&config, argc - 2, argv + 2));
    for (size_t index = 0; index < sizeof folders / sizeof *folders; ++index) {
        char path[4096];
        int length = snprintf(path, sizeof path, "%s/%s", argv[1], folders[index]);
        wchar_t *wide = length > 0 && (size_t)length < sizeof path ? Py_DecodeLocale(path, NULL) : NULL;
        if (wide == NULL) return 65;
        stop(PyWideStringList_Append(&config.module_search_paths, wide));
        PyMem_RawFree(wide);
    }
    stop(Py_InitializeFromConfig(&config));
    PyConfig_Clear(&config);
    return Py_RunMain();
}
