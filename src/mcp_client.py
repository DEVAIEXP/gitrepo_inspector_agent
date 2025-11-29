import os
import time

import httpx
from gradio_client import Client


class MCPClient:
    def __init__(self, github_token_override=None):
        # The Agent connects to the remote MCP Server
        self.mcp_url = os.getenv("MCP_SERVER_URL")
        if not self.mcp_url:
            raise ValueError("MCP_SERVER_URL not set in .env")

        # Hugging Face Spaces might be sleeping. We try 3 times.
        max_retries = 3
        for attempt in range(max_retries):
            try:
                # print(f"🔌 Connecting to MCP at {self.mcp_url} (Attempt {attempt+1}/{max_retries})...")
                self.client = Client(self.mcp_url)
                break  # Success! Exit loop
            except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.HTTPError, ValueError) as e:
                if attempt < max_retries - 1:
                    print(f"⚠️ MCP Connection Timeout (Space might be waking up). Retrying in 5s... Error: {e}")
                    time.sleep(5)
                else:
                    print("❌ Failed to connect to MCP after retries.")
                    raise e

        token = github_token_override or os.getenv("GITHUB_TOKEN")
        self.github_token = str(token) if token else ""

        # Keys map
        self.keys = {
            "gemini": os.getenv("GOOGLE_API_KEY"),
            "sambanova": os.getenv("SAMBANOVA_API_KEY"),
            "openai": os.getenv("OPENAI_API_KEY"),
            "nebius": os.getenv("NEBIUS_API_KEY"),
        }

    def _get_key(self, provider):
        return self.keys.get(provider.lower(), "")

    def sync_repository(self, repo_url: str):
        """Calls Sync Tool with Streaming Logs."""
        print(f"🔌 MCP Call: Syncing {repo_url}...")

        job = self.client.submit(str(repo_url), self.github_token, api_name="/sync_repository")

        final_result = ""

        for update in job:
            print(f"   🔄 [Sync Progress] {update}")
            final_result = update

        return final_result

    def analyze_issue(self, repo_url: str, issue_number: int, provider="gemini", model="gemini-2.0-flash"):
        """Calls Analysis Tool."""
        print(f"🔌 MCP Call: Analyze #{issue_number} using {provider}...")
        result = self.client.predict(
            str(repo_url), int(issue_number), str(provider), str(model), self.github_token, self._get_key(provider), api_name="/analyze_github_issue"
        )
        return result[0], result[1]

    def find_duplicates(self, repo_url: str, issue_number: int, provider="gemini", model="gemini-2.0-flash"):
        """Calls Deduplication Tool."""
        print(f"🔌 MCP Call: Deduplicate #{issue_number}...")
        result = self.client.predict(
            str(repo_url), int(issue_number), str(provider), str(model), self.github_token, self._get_key(provider), api_name="/find_duplicate_issues"
        )
        return result[0], result[1]

    def execute_action(self, repo_url: str, issue_number: int, comment: str, close: bool):
        """Calls Action Runner."""
        print(f"🔌 MCP Call: Executing action on #{issue_number}...")
        return self.client.predict(str(repo_url), int(issue_number), str(comment), bool(close), self.github_token, api_name="/reply_and_close_issue")
