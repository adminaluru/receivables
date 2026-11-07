#!/bin/sh
# Runs once, when the database volume is first created (postgres image: /docker-entrypoint-initdb.d).
# The image's built-in superuser is used ONLY here, to create what Azure Flexible Server gives you: an
# admin login that is NOT a superuser (CREATEROLE, owns the app's database). Everything after this
# (the migrate step, the app) uses that admin or the app's own login, never the superuser.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
     -v admin="$HW_ADMIN_USER" -v admin_password="$HW_ADMIN_PASSWORD" -v db="$HW_DB" <<'SQL'
CREATE ROLE :"admin" LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB CREATEROLE PASSWORD :'admin_password';
CREATE DATABASE :"db" OWNER :"admin";
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$HW_DB" -v admin="$HW_ADMIN_USER" <<'SQL'
ALTER SCHEMA public OWNER TO :"admin";
SQL
