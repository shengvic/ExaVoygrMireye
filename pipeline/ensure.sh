#!/bin/sh
# Make sure a dataset exists. Existing data is only rebuilt when REFRESH_DATA=yes, and a failed refresh keeps it.
if [ -f data/places.db ] && [ -f data/site.db ]; then
  [ "$REFRESH_DATA" = yes ] || { echo "Dataset present."; exit 0; }
  python -m pipeline.refresh || echo "Refresh failed. Keeping the current dataset."
  exit 0
fi
exec python -m pipeline.refresh
