#!/usr/bin/env bash
# hcad_download.sh - download the HCAD public data files used by hcad_build.py / hcad_checks.py.
# Usage: bash hcad_download.sh RAW_DIR      (RAW_DIR: a new, empty folder outside the project)
# Source page: https://hcad.org/pdata/pdata-property-downloads.html  (Harris Central Appraisal District)
# The files contain owner names and mailing addresses: keep RAW_DIR out of the project folder.
set -euo pipefail
RAW="$1"
UA="Mozilla/5.0 (data-research)"
mkdir -p "$RAW/y2025"
get() { curl -L --fail --retry 3 -C - -sS -A "$UA" -o "$2" "$1"; }

# needed by hcad_build.py (2026 certified roll)
get "https://download.hcad.org/data/CAMA/2026/Real_acct_owner.zip"       "$RAW/Real_acct_owner.zip"
get "https://download.hcad.org/data/CAMA/2026/Real_jur_exempt.zip"       "$RAW/Real_jur_exempt.zip"
get "https://download.hcad.org/data/CAMA/2026/Code_description_real.zip" "$RAW/Code_description_real.zip"

# needed only by hcad_checks.py (field-meaning checks)
get "https://download.hcad.org/data/CAMA/2026/Real_building_land.zip"    "$RAW/Real_building_land.zip"
get "https://download.hcad.org/data/CAMA/2025/Real_jur_exempt.zip"       "$RAW/y2025/Real_jur_exempt.zip"
get "https://www.hctax.net/Property/TaxRates"                            "$RAW/hctax_Property_TaxRates.html"

# layout documentation
get "https://hcad.org/assets/uploads/pdf/pdataCodebook.pdf"              "$RAW/pdataCodebook.pdf"
get "https://hcad.org/assets/uploads/pdf/Definition_help.pdf"            "$RAW/Definition_help.pdf"

# roll status (certified or preliminary, last update)
curl -sS -L -A "$UA" "https://hcad.org/actions/hcad-pdata/default/get-certification-flag?t=2026"; echo
ls -la "$RAW" "$RAW/y2025"
