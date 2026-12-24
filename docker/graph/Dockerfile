# FalkorDB with a user who can only read. The version is the one the tests run against.
FROM falkordb/falkordb-server:6.4.0-valkey@sha256:c8284fd40c7168bd248df89ff18ab405630a91ca0db60fe56882cbd18e88a73d

COPY --chmod=755 start.sh /usr/local/bin/start-graph
RUN mkdir -p /var/lib/falkordb/data && chown 10002:10002 /var/lib/falkordb/data
USER 10002:10002
EXPOSE 6379
ENTRYPOINT ["start-graph"]
