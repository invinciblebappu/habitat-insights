#!/usr/bin/env sh
# Back up the pilot server: a database dump plus every stored object, into server/backups/<timestamp>/.
# Run daily during fieldwork and copy the folder to an external drive.
set -eu
cd "$(dirname "$0")"
stamp=$(date +%Y%m%d-%H%M%S)
out="$PWD/backups/$stamp"
mkdir -p "$out/objects"
docker compose exec -T db pg_dump -U habitat -d habitat --format=custom > "$out/habitat.dump"
docker compose run --rm -v "$out/objects:/backup" --entrypoint sh objects-init -c \
  'mc alias set local http://objects:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc mirror --quiet local/habitat /backup'
echo "Backup written to $out"
