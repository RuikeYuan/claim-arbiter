"""
Hugging Face Spaces Entrypoint for Claim Arbiter.
Serves the multi-agent claim adjudication console on host 0.0.0.0 and port 7860.
"""
import os
import sys
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

# On Hugging Face Spaces, default to allow public access if no password is set
if not os.getenv("DUOZHI_CONSOLE_PASSWORD") and not os.getenv("DUOZHI_ALLOW_PUBLIC"):
    os.environ["DUOZHI_ALLOW_PUBLIC"] = "1"

from duozhi.console import main

if __name__ == "__main__":
    port = int(os.getenv("PORT", "7860"))
    sys.argv = [
        "console",
        "--host", "0.0.0.0",
        "--port", str(port),
        "--no-browser"
    ]
    main()
