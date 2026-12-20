# PoemReciter

A Chinese poem recitation flashcard tool available both as a console script and as a Flask web application.

## Run Locally (Python venv)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export KIMI_API_KEY="your_kimi_api_key"   # 或写入项目根目录的 .env 文件
python wsgi.py
```

### Kimi API 配置（逐句剖析解读功能）

逐句剖析解读默认调用 [Kimi 开放平台 (platform.kimi.com)](https://platform.kimi.com/) 的接口，首次请求某首诗的剖析后会缓存至本地 SQLite（`data/poem_reciter.db`），后续查看直接秒开。支持在环境变量或 `.env` 文件中配置：

```env
KIMI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxx
# 可选覆盖：
# KIMI_MODEL=kimi-k3.1-pro-highspeed
# KIMI_BASE_URL=https://api.moonshot.cn/v1
```

Then open `http://localhost:8000` in your browser.

To run the classic console version:

```bash
python3 PoemReciter.py
```

## Run with Docker (Local or GCP VM)

```bash
cp .env.example .env   # 填入 KIMI_API_KEY；公网部署请设置 POEM_RECITER_PASSWORD
docker compose up -d --build
```

By default, the container exposes host port `8083` (`http://localhost:8083`, mapped to container port `8000`). You can override the host port via `HOST_PORT` in `.env` or the environment:

```bash
HOST_PORT=5001 docker compose up -d --build
```

### Optional Nginx Reverse Proxy on GCP VM

If you are running Nginx on your GCP VM (e.g., alongside `StockTracker`), you can proxy traffic to the container:

```nginx
location /poems/ {
    proxy_pass http://127.0.0.1:8000/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

## Run Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
