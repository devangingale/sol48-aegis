"""Start the Marswalk API on http://localhost:8000 (offline; loads the data once, ~10 s).

    .venv\\Scripts\\python run_server.py

Interactive docs: http://localhost:8000/docs
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("backend.api:app", host="127.0.0.1", port=8000, log_level="info")
