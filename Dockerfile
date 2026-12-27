FROM public.ecr.aws/docker/library/node:22-bookworm-slim AS frontend

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./

RUN npm ci

COPY frontend/ ./

RUN npm run build
# 第二阶段：构建 Python 运行环境
FROM public.ecr.aws/docker/library/python:3.10-slim

WORKDIR /app

# 配置 Python 模块搜索路径
ENV PYTHONPATH=/app/src
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# 安装离线工作台所需的直接依赖
RUN pip install --no-cache-dir \
    fastapi==0.137.1 \
    pydantic==2.13.4 \
    uvicorn==0.49.0 \
    PyMySQL==1.2.3

# 复制后端源码和离线演练所需文件
COPY src/ ./src/
COPY scripts/demo/workshop.py ./scripts/demo/
COPY sql/week7/01_workshop.sql ./sql/week7/
COPY container_demo.py ./

# 从第一阶段复制前端构建产物
COPY --from=frontend /app/frontend/dist ./frontend/dist

# 创建持久化数据目录，并将所有权交给运行用户
RUN mkdir -p /app/lab-data && chown 10001:10001 /app/lab-data

# 使用非 root 用户运行服务
USER 10001

EXPOSE 18007

CMD ["python", "container_demo.py"]
