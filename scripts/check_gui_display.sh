#!/usr/bin/env bash
# Run inside the same X11 session as the GUI.
set -euo pipefail

if [[ -z ${DISPLAY:-} ]]; then
    echo "FAIL: DISPLAY is unset or empty" >&2
    exit 1
fi
echo "DISPLAY=$DISPLAY"
xdpyinfo | awk '/dimensions:|resolution:|depth of root window:|GLX|XTEST/'
if info=$(glxinfo -B); then
    echo "glxinfo -B exited 0"
    echo "$info"
else
    echo "FAIL: glxinfo could not query $DISPLAY" >&2
    echo "$info" >&2
    exit 1
fi
# glxinfo can exit successfully without a usable core context.
if ! awk '
    /^OpenGL renderer string: .+/ { renderer = 1 }
    /^OpenGL core profile version string: [0-9]+[.][0-9]+( |$)/ {
        split($6, v, ".")
        core = v[1] > 3 || (v[1] == 3 && v[2] >= 3)
    }
    /^OpenGL version string: [0-9]/ { legacy = 1 }
    END { exit !(renderer && core && legacy) }
' <<< "$info"; then
    echo "FAIL: need a renderer, OpenGL 3.3+ core and a legacy context" >&2
    exit 1
fi
echo "PASS: X11 and OpenGL contexts available"
