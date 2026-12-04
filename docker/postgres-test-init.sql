-- Disposable localhost-only test service. These are fixture credentials, not product credentials.
CREATE ROLE chargepilot_test LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD 'chargepilot_test_only';
CREATE DATABASE chargepilot_test;
GRANT CONNECT, CREATE ON DATABASE chargepilot_test TO chargepilot_test;
\connect chargepilot_test
REVOKE ALL ON SCHEMA public FROM PUBLIC;
