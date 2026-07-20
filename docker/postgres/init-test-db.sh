#!/bin/bash
# Runs once, only when the postgres_data volume is first initialized, via
# Postgres's /docker-entrypoint-initdb.d convention. Creates a second
# database dedicated to the test suite so `make test` never touches dev data.
# If the volume already exists from before this script was added, reset it
# with `make nuke` to pick this up.
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE DATABASE "$POSTGRES_TEST_DB";
EOSQL
