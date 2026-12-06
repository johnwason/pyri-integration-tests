#!/bin/sh
# Run the integration tests in a podman container with no network access.
#
# The PyRI repositories and robotraconteur-mini-training-sim are expected next to this repository (as pyri-cli's
# clone command lays them out). Each is mounted read-only and installed in the container from a copy, with no
# network: the image (podman/Containerfile) has all the third-party dependencies.
#
# Usage: podman/run_tests.sh [pytest arguments]
# Environment:
#   PYTHON_VERSION  Python version of the image (default 3.14). The image is built if it does not exist.
#   PYRI_SRC_DIR    Directory with the repositories (default: the parent of this repository)
#   PYRI_TEST_OUT   Directory for the logs (default: a new directory under /tmp)
#   REBUILD_IMAGE   Set to 1 to rebuild the image
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
src="${PYRI_SRC_DIR:-$(dirname "$repo")}"
py="${PYTHON_VERSION:-3.14}"
image="localhost/pyri-integration-tests:py$py"
out="${PYRI_TEST_OUT:-$(mktemp -d /tmp/pyri-integration-tests.XXXXXX)}"
mkdir -p "$out"

PACKAGES="pyri-common pyri-variable-storage pyri-device-manager pyri-devices-states pyri-sandbox pyri-program-master
pyri-robotics pyri-vision pyri-core robotraconteur-mini-training-sim pyri-integration-tests"

if [ "${REBUILD_IMAGE:-0}" = 1 ] || ! podman image exists "$image"; then
    podman build --build-arg "PYTHON_VERSION=$py" -t "$image" -f "$here/Containerfile" "$here"
fi

mounts=""
for p in $PACKAGES; do
    [ -d "$src/$p" ] || { echo "Missing repository: $src/$p" >&2; exit 1; }
    mounts="$mounts -v $src/$p:/src/$p:ro,Z"
done

# shellcheck disable=SC2086
podman run --rm --network none --shm-size=1g $mounts -v "$out:/out:Z" \
    -e PACKAGES="$PACKAGES" -e PYRI_TEST_LOG_DIR=/out/logs "$image" sh -euc '
        mkdir /work
        for p in $PACKAGES; do
            cp -r "/src/$p" "/work/$p"
            rm -rf "/work/$p/build" "/work/$p/.git"
        done
        cd /work
        pip install --quiet --root-user-action=ignore --disable-pip-version-check --no-index --no-deps \
            --no-build-isolation $(for p in $PACKAGES; do echo "./$p"; done)
        cd /work/pyri-integration-tests
        exec python -m pytest -v -p no:cacheprovider --junitxml=/out/junit.xml "$@"
    ' sh "$@" && status=0 || status=$?

echo "Logs and results: $out"
exit $status
