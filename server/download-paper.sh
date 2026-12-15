#!/usr/bin/env bash
# Download the exact Paper build used in this project and verify its checksum.
set -euo pipefail
cd "$(dirname "$0")"
JAR=paper-1.21.6-48.jar
SHA=35e2dfa66b3491b9d2f0bb033679fa5aca1e1fdf097e7a06a80ce8afeda5c214
[ -f "$JAR" ] || curl -fL "https://fill-data.papermc.io/v1/objects/$SHA/$JAR" -o "$JAR"
echo "$SHA  $JAR" | sha256sum -c -
