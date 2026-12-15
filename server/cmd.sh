#!/usr/bin/env bash
# Send one console command to the running server, e.g. ./cmd.sh "op YourName"
cd "$(dirname "$0")"; echo "$*" >> console.in
