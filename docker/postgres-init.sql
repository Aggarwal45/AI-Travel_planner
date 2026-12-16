-- Postgres runs this file once, when its volume is still empty.
-- The trips are in the database "travel". The hotel server only needs the review vectors,
-- so it gets its own user and its own database and cannot read anybody's trips.

\getenv password REVIEWS_PASSWORD
CREATE ROLE reviews LOGIN PASSWORD :'password';
CREATE DATABASE reviews OWNER reviews;

-- By default, every user may open every database.
REVOKE CONNECT ON DATABASE travel FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;

\connect reviews
CREATE EXTENSION vector;
