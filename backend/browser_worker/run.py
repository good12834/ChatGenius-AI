"""Run the isolated browser worker."""

import os

from browser_worker.app import app

if __name__ == "__main__":
    app.run(
        host=os.getenv("BROWSER_WORKER_HOST", "0.0.0.0"),
        port=int(os.getenv("BROWSER_WORKER_PORT", "5055")),
        threaded=True,
    )
