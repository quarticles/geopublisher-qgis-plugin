#!/bin/sh
# Take process-data's FTL generator and text checks into the plugin, trimmed to what it uses.
#
#   tools/sync_process_data_ftl.sh [process-data checkout] [ref]
#
# Defaults: ~/quarticle/quarticle_git/process-data and origin/main. tools/ftl_extract.py copies the
# definitions the plugin uses (TAKE there) from ftl_templates.py and ftl_validator.py at that ref,
# line for line, and leaves out the rest: rendering with GeoServer's engine (Java or Docker, jars
# downloaded into ~/.cache), gdalinfo, PyYAML, none of which a QGIS plugin may run. The .ftl assets
# are copied as they are. geopublisher/core/ftl/SOURCE records the commit. Never edit the copies:
# change process-data and sync again.
set -eu

repo=${1:-$HOME/quarticle/quarticle_git/process-data}
ref=${2:-origin/main}
here=$(cd "$(dirname "$0")/.." && pwd)
dest=$here/geopublisher/core/ftl
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

git -C "$repo" fetch -q origin
commit=$(git -C "$repo" rev-parse --short "$ref")
date=$(git -C "$repo" log -1 --format=%cs "$commit")

mkdir -p "$dest/ftl_assets"
for f in ftl_templates.py ftl_validator.py; do
    git -C "$repo" show "$commit:src/methods/$f" > "$tmp/$f"
    python3 "$here/tools/ftl_extract.py" "$tmp/$f" "$commit ($date) src/methods/$f" > "$dest/$f"
done
rm -f "$dest"/ftl_assets/*.ftl
for f in $(git -C "$repo" ls-tree --name-only "$commit" src/methods/ftl_assets/); do
    git -C "$repo" show "$commit:$f" > "$dest/ftl_assets/$(basename "$f")"
done

cat > "$dest/SOURCE" <<EOT
process-data $commit ($date)
src/methods/ftl_templates.py, src/methods/ftl_validator.py: trimmed by tools/ftl_extract.py to the
definitions the plugin uses (TAKE), each copied line for line. src/methods/ftl_assets/*.ftl: unchanged.
Made by tools/sync_process_data_ftl.sh. Don't edit these files here.
EOT
echo "Synced process-data $commit into $dest"
