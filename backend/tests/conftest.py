import os

# Integration tests run the real app against a throwaway Postgres database.
# app.database reads DATABASE_URL when it's imported, so point it at the test
# database before anything imports the app.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
