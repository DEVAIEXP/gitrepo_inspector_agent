import os

import uvicorn


if __name__ == "__main__":
    port = int(os.getenv("BL_SERVER_PORT", 8000))
    host = os.getenv("BL_SERVER_HOST", "0.0.0.0")

    print(f"🚀 Starting Agent via Module execution on {host}:{port}")
    uvicorn.run("src.main:app", host=host, port=port, reload=False)
