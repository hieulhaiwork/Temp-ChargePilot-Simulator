"""Never use the developer's DATABASE_URL or .env database in tests.

Configure a unique schema URL before cached application settings are imported.
Only pytest fixtures create/migrate/drop the generated schema.
"""

import os
from uuid import uuid4

os.environ["DATABASE_URL"] = ""
os.environ["APP_ENV"] = "test"
os.environ["LLM_PROVIDER"] = "openai"
os.environ["OPENAI_BASE_URL"] = ""
os.environ["AGENT_DEMO_SERVICES"] = "false"
os.environ["INTERACTIVE_SCENARIO"] = ""
os.environ["G7_ISOLATED_CHECKPOINT"] = "false"
os.environ["G7_TEST_SCHEMA"] = f"cp_test_{uuid4().hex}"

if os.environ.get("TEST_DATABASE_URL"):
    from scripts.pg_test_schema import schema_url

    os.environ["DATABASE_URL"] = schema_url(os.environ["G7_TEST_SCHEMA"])
