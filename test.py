#!/usr/bin/env python3
"""
Compile gps-sdr-sim with full control over compilation flags.

Usage:
    python test.py [options]

Options:
    --source-dir DIR       Path to gps-sdr-sim source directory (default: /home/dev/Code/gps-sdr-sim)
    --user-motion-size N   Set USER_MOTION_SIZE (seconds). Default: 3000
    --optimization LEVEL   Optimization flag, e.g. -O0, -O1, -O2, -O3 (default: -O3)
    --cflags FLAGS         Extra compiler flags (e.g. "-Wall -DDEBUG")
    --output FILE          Name of output executable (default: gps-sdr-sim)
    --clean                Run 'make clean' before building
    --use-make             Force use of 'make' (fallback to gcc if Makefile missing)
    --no-make              Force direct gcc compilation
    --help, -h             Show this help

If --use-make is used (or Makefile exists), the script builds with:
    make USER_MOTION_SIZE=<value> CFLAGS="<optimization> <cflags>"
Otherwise it runs:
    gcc gpssim.c getopt.c -lm <optimization> <cflags> -DUSER_MOTION_SIZE=<value> -o <output>

Any additional make variables can be passed as --cflags (for gcc) or are
automatically forwarded to make when using --use-make.
"""

import os
import sys
import subprocess
import argparse
from pathlib import Path

# ----------------------------------------------------------------------
# Configuration section – edit these defaults as you like
# ----------------------------------------------------------------------
DEFAULT_SOURCE_DIR = "/home/dev/Code/gps-sdr-sim"
DEFAULT_USER_MOTION_SIZE = "3000"       # seconds (standard value from README)
DEFAULT_OPTIMIZATION = "-O3"
DEFAULT_EXTRA_CFLAGS = ""               # e.g. "-Wall -Wextra"
DEFAULT_OUTPUT = "gps-sdr-sim"
DEFAULT_USE_MAKE = None                 # None = auto-detect (prefer make if Makefile exists)
# ----------------------------------------------------------------------

def parse_arguments():
    parser = argparse.ArgumentParser(description="Compile gps-sdr-sim with explicit flags")
    parser.add_argument("--source-dir", default=DEFAULT_SOURCE_DIR,
                        help=f"Source directory (default: {DEFAULT_SOURCE_DIR})")
    parser.add_argument("--user-motion-size", default=DEFAULT_USER_MOTION_SIZE,
                        help=f"USER_MOTION_SIZE in seconds (default: {DEFAULT_USER_MOTION_SIZE})")
    parser.add_argument("--optimization", default=DEFAULT_OPTIMIZATION,
                        help=f"Optimization flag (default: {DEFAULT_OPTIMIZATION})")
    parser.add_argument("--cflags", default=DEFAULT_EXTRA_CFLAGS,
                        help=f"Extra compiler flags (default: '{DEFAULT_EXTRA_CFLAGS}')")
    parser.add_argument("--output", default=DEFAULT_OUTPUT,
                        help=f"Output executable name (default: {DEFAULT_OUTPUT})")
    parser.add_argument("--clean", action="store_true",
                        help="Run 'make clean' before building (only when using make)")
    parser.add_argument("--use-make", action="store_true",
                        help="Force using make (fail if no Makefile)")
    parser.add_argument("--no-make", action="store_true",
                        help="Force direct gcc compilation, ignore Makefile")
    return parser.parse_args()

def build_with_make(source_dir, user_motion_size, optimization, extra_cflags, output, clean):
    """Build using make with the given variables."""
    # Build the make command line
    cmd = ["make"]
    # Set USER_MOTION_SIZE
    cmd.append(f"USER_MOTION_SIZE={user_motion_size}")
    # Combine CFLAGS: optimization + extra flags
    # Note: The original Makefile may define its own CFLAGS; we override or extend.
    # To be safe, we set CFLAGS completely, but some Makefiles append. We'll set
    # an environment variable or command line override. Using command line:
    #   make CFLAGS="-O3 -Wall" ...
    # This replaces the Makefile's CFLAGS. If you want to append, adjust accordingly.
    cflags_value = f"{optimization} {extra_cflags}".strip()
    if cflags_value:
        cmd.append(f"CFLAGS={cflags_value}")
    if output != DEFAULT_OUTPUT:
        # The Makefile likely uses 'gps-sdr-sim' as target. Override the target name?
        # Simpler: we can rename after build. But many Makefiles have a variable.
        # We'll assume the output name is fixed; we'll copy/rename after build.
        print(f"Warning: '--output {output}' with make: Makefile may ignore. Will rename after build.")
    if clean:
        subprocess.run(["make", "clean"], cwd=source_dir, check=False)
    print(f"Running: {' '.join(cmd)} in {source_dir}")
    result = subprocess.run(cmd, cwd=source_dir)
    if result.returncode != 0:
        sys.exit(f"Make failed with code {result.returncode}")
    # If output name differs, rename the built executable
    built_exe = source_dir / "gps-sdr-sim"
    if output != DEFAULT_OUTPUT and built_exe.exists():
        target = Path(output) if os.path.isabs(output) else Path.cwd() / output
        built_exe.rename(target)
        print(f"Renamed built executable to {target}")
    else:
        print(f"Build successful. Executable: {built_exe}")

def build_with_gcc(source_dir, user_motion_size, optimization, extra_cflags, output):
    """Direct gcc compilation."""
    source_files = ["gpssim.c", "getopt.c"]
    for sf in source_files:
        if not (source_dir / sf).exists():
            sys.exit(f"Source file {sf} not found in {source_dir}")
    cmd = [
        "gcc",
        str(source_dir / "gpssim.c"),
        str(source_dir / "getopt.c"),
        "-lm",
        optimization,
        f"-DUSER_MOTION_SIZE={user_motion_size}",
        "-o", output,
    ]
    if extra_cflags:
        cmd.extend(extra_cflags.split())
    print(f"Running: {' '.join(cmd)}")
    result = subprocess.run(cmd)
    if result.returncode != 0:
        sys.exit(f"gcc compilation failed with code {result.returncode}")
    print(f"Build successful. Executable: {output}")

def main():
    args = parse_arguments()
    source_dir = Path(args.source_dir).resolve()
    if not source_dir.is_dir():
        sys.exit(f"Source directory not found: {source_dir}")

    # Decide build method
    use_make = args.use_make
    if args.no_make:
        use_make = False
    if use_make is None:   # auto-detect
        use_make = (source_dir / "Makefile").exists()

    if use_make:
        if not (source_dir / "Makefile").exists():
            sys.exit(f"Makefile not found in {source_dir} and --use-make was specified.")
        build_with_make(
            source_dir=source_dir,
            user_motion_size=args.user_motion_size,
            optimization=args.optimization,
            extra_cflags=args.cflags,
            output=args.output,
            clean=args.clean,
        )
    else:
        build_with_gcc(
            source_dir=source_dir,
            user_motion_size=args.user_motion_size,
            optimization=args.optimization,
            extra_cflags=args.cflags,
            output=args.output,
        )

if __name__ == "__main__":
    main()