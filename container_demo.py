from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from scripts.week7_lab import OfflineLab, create_app


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        lab = OfflineLab(Path(tmp) / "lab.sqlite", delay=0.1)
        app = create_app(lab)

        uvicorn.run(app, host="0.0.0.0", port=18007)
