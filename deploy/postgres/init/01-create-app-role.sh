#!/usr/bin/env bash
# Runs once, when the Postgres container initialises an empty data directory.
#
# The official image's POSTGRES_USER is a SUPERUSER, and superusers silently bypass Row-Level
# Security. So the application gets its own NON-superuser role that owns the app database.
set -euo pipefail

: "${APP_DB_USER:?APP_DB_USER is required}"
: "${APP_DB_PASSWORD:?APP_DB_PASSWORD is required}"
: "${APP_DB_NAME:?APP_DB_NAME is required}"

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=app_user="$APP_DB_USER" --set=app_password="$APP_DB_PASSWORD" --set=app_db="$APP_DB_NAME" <<'SQL'
-- CREATEDB lets the test suite create and drop its own throw-away database.
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password' NOSUPERUSER NOCREATEROLE CREATEDB;
CREATE DATABASE :"app_db" OWNER :"app_user";
SQL
