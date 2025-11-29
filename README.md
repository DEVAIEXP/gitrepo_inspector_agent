<p align="center">
  <img src="https://huggingface.co/datasets/DEVAIEXP/assets/resolve/main/gitrepo_inspector_logo.PNG" alt="GitRepo Inspector Logo" width="300"/>
</p>

# 🤖 GitRepo Inspector: The Workflow Agent

**An autonomous, back-end AI agent for continuous GitHub issue analysis.**

[![Powered by Blaxel](https://img.shields.io/badge/Powered%20by-Blaxel-blueviolet)](https://blaxel.ai/)
[![Built with LangGraph](https://img.shields.io/badge/Built%20with-LangGraph-brightgreen)](https://langchain.com)
[![System Component](https://img.shields.io/badge/Role-System%20Component-lightgrey)](https://huggingface.co/spaces/MCP-1st-Birthday/gitrepo_inspector_dashboard)

> **💡 Part 2 of the GitRepo Inspector Ecosystem**

---

## 🎯 The Role of This Agent

This is the **autonomous engine** of the GitRepo Inspector system. Unlike the user-facing Dashboard or the MCP Server, this agent operates silently in the background.

Its single purpose is to **proactively and continuously triage repositories**. It runs on a schedule via Blaxel, finds issues that need analysis, uses the tools from our **MCP Server (Track 1 app)**, and saves the results to the shared PostgreSQL database for the **Dashboard (Track 2 app)** to display.

### Project Architecture Placement

```
┌─────────────────────────┐      ┌───────────────────────────┐      ┌──────────────────────────┐
│   MCP Server (App 1)    │      │    Workflow Agent (App 2) │      │ Dashboard & Chat (App 3) │
│  (Track 1 - Tools)      │ ───> │ (This App - Autonomous)   │ ───> │  (Track 2 - UI/Agent)    │
└─────────────────────────┘      └───────────────────────────┘      └──────────────────────────┘
           ▲                                  │                                  │
           └──────────────────────────────────┴──────────────────────────────────┘
                                              │
                                    ┌──────────────────┐
                                    │  PostgreSQL DB   │
                                    │  (Shared State)  │
                                    └──────────────────┘
```

---

## ✨ Key Features

-   **Autonomous & Scheduled Operation**: Designed to be deployed as a cron job on Blaxel, ensuring repositories are always kept up-to-date without manual intervention.
-   **Fair Repository Rotation**: Intelligently queries the database to find the least recently processed repository, ensuring all monitored repos get attention.
-   **Robust LangGraph Workflow**: The agent's logic is built as a resilient state machine using LangGraph, handling the flow from queue checking to data persistence.
-   **Efficient Pre-Checks**: First checks if an issue is a duplicate before running the more expensive resolution analysis to save on token costs.
-   **Intelligent Queueing**: Automatically picks up open issues that have never been analyzed or where a previous analysis resulted in an error.
-   **Built-in Rate Limiting**: A database-driven mechanism prevents spamming LLM provider APIs, respecting cooldown periods.

---

## ⚙️ How It Works: The LangGraph Workflow

The agent follows a deterministic graph for each issue it processes:

1.  **Sync Repository**: Checks if the target repository has been synced recently via the MCP tool. If not, it triggers a sync.
2.  **Check Queue**: Fetches the next available issue from the database that is open and has no valid analysis report. If the queue is empty, the run ends.
3.  **Check API Limits**: Pauses execution if the selected LLM provider is on a cooldown to respect rate limits.
4.  **Analyze for Duplicates**: The first AI step. It calls the `find_duplicate_issues` tool on the MCP Server.
5.  **Conditional Path**:
    -   If a duplicate is found, the agent proceeds directly to deciding the action.
    -   If not a duplicate, it proceeds to the next analysis step.
6.  **Analyze for Resolution**: Calls the `analyze_github_issue` tool on the MCP Server to determine if the issue has been resolved.
7.  **Decide Action**: Based on the analysis verdict (`duplicate`, `resolved`, etc.), it formulates a `proposed_action` JSON, such as closing the issue with a specific comment.
8.  **Persist Results**: Saves the full analysis report, the agent's thought process, and the proposed action into the PostgreSQL database. This data then becomes visible in the Dashboard.

---

## 💻 Technology Stack

-   **Backend Framework**: FastAPI
-   **Agent Logic**: LangGraph
-   **Deployment Platform**: Blaxel
-   **Database**: PostgreSQL (via Psycopg2)
-   **MCP Communication**: `gradio_client` targeting our Track 1 MCP Server

---

## 🚀 Deployment

This agent is designed to be deployed as a serverless agent on **Blaxel**. The `blaxel.toml` file contains the configuration for production and development environments. It is triggered via HTTP requests, which can be configured as scheduled jobs within the Blaxel platform.

There is **no user interface** for this application; it is a pure backend service. Its activity and logs are made visible to the end-user through the **GitRepo Inspector Dashboard**.