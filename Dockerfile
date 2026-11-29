# 多智能体可信研判系统 · 演示操作台
# 只调用大模型 API，不需要显卡；2 核 4GB 即可
FROM python:3.12-slim

# 国内服务器可在构建时换 pip 源：docker compose build --build-arg PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_INDEX=https://pypi.org/simple
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 TZ=Asia/Shanghai \
    DUOZHI_CACHE_DIR=/app/cache \
    DUOZHI_ALLOW_PUBLIC=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -i "$PIP_INDEX" -r requirements.txt
COPY duozhi ./duozhi
COPY tools ./tools
COPY docs ./docs
COPY data ./data
COPY run_samples.py pack_latest.py ./

# 数据、运行结果、缓存都挂到宿主机，容器删了也不丢
VOLUME ["/app/data", "/app/runs", "/app/cache"]
EXPOSE 8765
CMD ["python", "-m", "duozhi.console", "--host", "0.0.0.0", "--port", "8765", "--data", "/app/data", "--no-browser"]
