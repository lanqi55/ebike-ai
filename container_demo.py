from pathlib import Path

import uvicorn

from scripts.demo.workshop import OfflineLab, create_app


if __name__ == "__main__":
    # 使用固定的演示数据库路径
    db_path = Path("/app/lab-data/lab.sqlite")

    # 允许复用已初始化的演示数据库
    lab = OfflineLab(db_path, delay=0.1, reuse=True)
    app = create_app(lab)

    uvicorn.run(app, host="0.0.0.0", port=18007)
