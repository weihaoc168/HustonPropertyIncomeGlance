#!/usr/bin/env bash
# zillow_download.sh - download the four Zillow Research public CSV files.
#
# Source: Zillow Research data page, https://www.zillow.com/research/data/
# (published by Zillow for reuse with attribution). Only the published CSV
# files are fetched - no web pages, listings or logged-in content.
#
# Usage:  bash zillow_download.sh <raw_dir>
# <raw_dir> should be a new, empty folder outside the project folder. Nothing
# but the downloaded files goes in it.
#
# A file that is already complete (same size as the server copy) is skipped;
# a partial file is resumed; a file larger than the server copy is discarded
# and fetched again. To force a fresh copy, delete the file first.
set -euo pipefail

RAW="${1:?usage: bash zillow_download.sh <raw_dir>}"
mkdir -p "$RAW"
cd "$RAW"

UA="Mozilla/5.0 (compatible; data-fetch/1.0)"
BASE="https://files.zillowstatic.com/research/public_csvs"

URLS=(
  "$BASE/zhvi/Zip_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
  "$BASE/zhvi/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
  "$BASE/zori/Zip_zori_uc_sfrcondomfr_sm_month.csv"
  "$BASE/zori/County_zori_uc_sfrcondomfr_sm_month.csv"
)

for u in "${URLS[@]}"; do
  f="$(basename "$u")"
  remote="$(curl -sIL --fail --retry 3 -A "$UA" "$u" \
            | tr -d '\r' | awk 'tolower($1)=="content-length:" {n=$2} END {print n}')"
  if [ -f "$f" ] && [ -n "$remote" ]; then
    local_size="$(wc -c < "$f" | tr -d ' ')"
    if [ "$local_size" = "$remote" ]; then
      echo "complete, skipped   $local_size bytes  $f"
      continue
    elif [ "$local_size" -gt "$remote" ]; then
      echo "local copy larger than server copy, re-downloading  $f"
      rm -f "$f"
    fi
  fi
  curl -L --fail --retry 3 -C - -A "$UA" -sS -o "$f" \
       -w "%{http_code} %{size_download} bytes  $f\n" "$u"
done

ls -l "$RAW"
