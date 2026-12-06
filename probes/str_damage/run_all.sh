#!/bin/sh
# Regenerate every grid CSV in results/ (4 worker processes, one grid at a time).
set -e
cd "$(dirname "$0")/../.."
for grid in beasts missile armour weapons builds mirror; do
    .venv/bin/python probes/str_damage/run_grid.py "$grid" "probes/str_damage/results/$grid.csv"
done
