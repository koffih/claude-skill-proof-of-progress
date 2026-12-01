#!/usr/bin/env bash
# Test bench: everything in a throwaway store and a throwaway settings file.
cd "$(dirname "$0")/.." && exec python3 tests/bench.py
