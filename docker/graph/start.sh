#!/bin/sh
# Starts FalkorDB with two users: "default" may do everything, "reader" may only run read-only
# queries on the graph. The passwords come from the environment and are kept as hashes.
set -eu
: "${GRAPH_PASSWORD:?set the password of the user who publishes the graph}"
: "${GRAPH_READER_PASSWORD:?set the password of the user who reads it}"

hash() { printf %s "$1" | sha256sum | cut -d ' ' -f 1; }

users="$(mktemp)"
cat > "$users" <<USERS
user default on #$(hash "$GRAPH_PASSWORD") ~* &* +@all
user reader on #$(hash "$GRAPH_READER_PASSWORD") resetchannels ~customers* -@all +graph.ro_query +graph.explain +ping +info +hello +auth +client|setinfo
USERS
unset GRAPH_PASSWORD GRAPH_READER_PASSWORD

# A saved graph survives a restart. Losing the last minute costs nothing: it is published again.
exec redis-server --port 6379 --aclfile "$users" \
  --dir "${GRAPH_DATA:-/var/lib/falkordb/data}" --dbfilename graph.rdb --save 60 1 --appendonly no \
  --loadmodule "${GRAPH_MODULE:-/var/lib/falkordb/bin/falkordb.so}" \
  MAX_QUEUED_QUERIES 25 TIMEOUT_DEFAULT 5000 TIMEOUT_MAX 60000 RESULTSET_SIZE 10000
