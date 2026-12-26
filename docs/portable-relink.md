# Verify Qt DLL replacement in the portable text beta

The portable distribution keeps library DLLs outside the executable. A user can replace them with ABI-compatible modified builds under the applicable Qt license. Keep an original copy of the release for comparison.

## Baseline

Extract the entire portable ZIP into a writable directory. The executable is beside an _internal directory. Use the supplied tests/portable_beta_probe.py from the application source.

In PowerShell:

    $env:QT_QPA_PLATFORM = "offscreen"
    .\NexusDesktop.exe --nexus-python-worker C:\Example\portable_beta_probe.py

Check the generated .nexus_stdout.txt beside the probe. The stock Qt SVG library reports an SVG default size of 12x9 and successful raster rendering.

## Build a test replacement

Use the supplied Qt SVG 6.12.1 corresponding source and the official matching Qt Base 6.12.1 Windows MSVC2022 development components (headers, import libraries and build tools). Use a compatible Microsoft x64 C++ toolchain, CMake 3.25 or newer, and Ninja. Build the module using the standard Qt build environment. Microsoft's open-source-dependency Build Tools route is free when its applicable terms are met.

Make a test-only change in src/svg/qsvgrenderer.cpp within QSvgRenderer::defaultSize(). Change:

    return d->render->size();

to:

    return d->render->size() + QSize(1, 0);

From an initialized x64 developer command environment:

    cmake -S C:\Example\qtsvg-everywhere-src-6.12.1 -B C:\Example\svg-build -G Ninja -DCMAKE_PREFIX_PATH=C:/Example/Qt -DCMAKE_BUILD_TYPE=Release -DQT_BUILD_TESTS=OFF -DQT_BUILD_EXAMPLES=OFF
    cmake --build C:\Example\svg-build --target Svg --parallel 4

In a separate copy of the portable package, replace _internal\PyQt6\Qt6\bin\Qt6Svg.dll with the resulting compatible Qt6Svg.dll. Run the supplied probe again. Expected behavior is 13x9 and successful raster rendering. The modified DLL belongs only in your test copy.

Other Qt DLLs can be replaced in the same way with compatible builds; plugins live under _internal\PyQt6\Qt6\plugins. To rebuild the application with custom libraries, install the compatible Qt/PyQt replacement wheel or substitute the compatible library in the clean build environment and run the README build recipe.

The stock beta uses unmodified vendor Qt libraries. This test documents the mechanism; consult the release verification status for the recorded result.
