# 独立机器部署方案

## 适用范围与文档关系

本文面向「把 AI Brain 部署到一台独立 Linux 服务器并长期运行」的场景，覆盖从主机准备、镜像、配置、网络、验收、备份恢复到日常运维的完整路径。

- 本地开发 / v1 演示：见 [部署流程](deployment.md)。
- 已落地的局域网 Mac mini 实例参数与验收记录：见本文[附录 A](#附录-a实际部署实例--局域网-mac-mini19216825219)。
- 监控指标与告警策略：见 [监控配置](monitoring.md)。
- 故障分级与处置：见 [故障响应](incident-response.md)。
- 密钥与权限规范：见 [安全规范](../06-standards/security.md)。

本文以仓库自带的 `docker-compose.prod.yml` 为推荐生产编排：它在 `docker-compose.yml` 的 6 个服务基础上补齐了 `restart`、容器健康检查、日志轮转与回环端口绑定。两个编排文件都显式声明 `name: e-ai-brain`，因此无论部署目录名是什么，命名卷都固定为 `e-ai-brain_postgres_data` 与 `e-ai-brain_minio_data`，切换编排不会换卷丢数据。

## 1. 主机与系统基线

### 硬件建议

| 场景 | CPU | 内存 | 磁盘 | 说明 |
|------|-----|------|------|------|
| 试点 / 小团队（< 20 人） | 4 核 | 8 GB | 100 GB SSD | PostgreSQL 18 + pgvector、Redis、MinIO、API、Worker、Web 同机 |
| 正式使用（20–100 人） | 8 核 | 16 GB | 300 GB SSD | 知识文档与向量增长较快，预留备份空间 |
| 大规模 / 知识库密集 | 按监控扩容 | 32 GB+ | 500 GB+ SSD | 建议拆分 PostgreSQL / MinIO 到独立主机 |

磁盘需为 PostgreSQL 数据卷、MinIO 对象存储、每日备份和 Docker 镜像各留足空间；生产主机建议至少保留 30% 空闲磁盘。

### 软件基线

| 组件 | 要求 |
|------|------|
| 操作系统 | Linux x86_64（Ubuntu 22.04/24.04 LTS、Rocky/AlmaLinux 9 等），内核 5.10+ |
| Docker Engine | 24.0+，Docker Compose v2.24+ |
| Git | 任意维护版本，用于拉取源码 |
| 网络 | 首次部署需能访问 Docker Hub、PyPI、npm registry（或配置内网镜像源/离线导入） |
| 时间同步 | 启用 chrony / systemd-timesyncd，审计与迁移账本依赖正确时间 |
| 防火墙 | ufw 或 firewalld，仅开放必要入口 |

### 主机初始化

```bash
# 安装 Docker Engine 与 Compose 插件（以 Ubuntu 为例，生产请固定版本）
sudo apt-get update
sudo apt-get install -y ca-certificates curl git chrony
sudo chronyc makestep

# 创建运行用户并加入 docker 组（按需使用非 root 运维账号）
sudo useradd -m -s /bin/bash ai_brain
sudo usermod -aG docker ai_brain

# 部署目录
sudo mkdir -p /opt/e-ai-brain
sudo chown -R ai_brain:ai_brain /opt/e-ai-brain
```

不要在生产主机上直接复用开发机的 `.env`；密钥、Token 和内网地址必须重新生成。

## 2. 镜像准备

`docker-compose.yml` 与 `.env.example` 默认 `PGVECTOR_IMAGE=e-ai-brain-postgres-pgvector:0.8.2-pg18-trixie`。**这是本地镜像别名，不是 Docker Hub 上可拉取的镜像名**，直接在新机器执行 `docker compose up -d --build` 会报镜像不存在。二选一处理：

### 方案 A（推荐，可访问 Docker Hub）：改用官方镜像

在 `.env` 中设置：

```bash
PGVECTOR_IMAGE=pgvector/pgvector:0.8.2-pg18-trixie
```

必须与已有数据卷的 PostgreSQL 主版本一致（当前为 PG18）。**严禁**把已有 PG18 数据卷挂载到 PG16 镜像。官方 PG18 镜像默认 `PGDATA=/var/lib/postgresql/18/docker`，与本项目数据卷挂载点 `/var/lib/postgresql/data` 不一致会报「in 18+, these Docker images are configured to store database data in a format...」，两个 compose 文件已显式设置 `PGDATA: /var/lib/postgresql/data` 规避该问题。

### 方案 B（Docker Hub 不可达，但可访问 GitHub / Alpine 源）：本地构建同版本镜像

```bash
docker build -f infra/docker/postgres-pgvector.Dockerfile \
  --build-arg POSTGRES_BASE_IMAGE=postgres:18-alpine \
  --build-arg PGVECTOR_REF=v0.8.2 \
  -t e-ai-brain-postgres-pgvector:0.8.2-pg18-trixie .
```

构建 tag 必须与 `.env` 中 `PGVECTOR_IMAGE` 完全一致。`infra/docker/postgres-pgvector.Dockerfile` 只打包 pgvector 扩展，不打包应用 SQL；应用迁移由 API 入口执行，详见 [部署流程](deployment.md#数据库迁移执行边界)。

> **前提说明**：该 Dockerfile 的 builder 阶段会执行 `apk add` 并 `git clone https://github.com/pgvector/pgvector.git`，同时需要能拉取 `postgres:18-alpine`。因此方案 B 只解决 Docker Hub 主镜像不可达，**不是完全离线方案**。若 GitHub 或 Alpine 源同样不可达，请改用下方「离线分发」在有外网的机器预构建镜像后 `docker load` 导入。

### 离线分发与版本固定

`api`、`web` 镜像默认构建为隐式 `latest`。生产建议按发布日期打固定 tag 并在升级时切换；离线环境需把 PostgreSQL 镜像、构建基础镜像（`postgres:18-alpine` / `python:3.11-slim` / `node:22-alpine`）、`alpine:3.20`（备份脚本用）以及应用镜像一并导入。

在有外网的机器上导出并导入：

```bash
# 导出（把 <tag> 换成实际固定 tag，例如 2026-12-24）
docker save e-ai-brain-postgres-pgvector:0.8.2-pg18-trixie \
  e-ai-brain-api:<tag> e-ai-brain-web:<tag> alpine:3.20 \
  | gzip > ai-brain-images.tar.gz

# 在独立机器上导入
docker load -i ai-brain-images.tar.gz
```

或推送到内网 Registry 后从 Registry 构建/拉取：

```bash
docker tag e-ai-brain-api:<tag> registry.internal/ai-brain/api:<tag>
docker push registry.internal/ai-brain/api:<tag>
```

`api.Dockerfile` 构建时执行 `pip install --no-cache-dir .`，`web.Dockerfile` 执行 `npm ci && npm run build`。受限网络下可在构建阶段指定镜像源，无需改 Dockerfile：

```bash
docker compose -f docker-compose.prod.yml build \
  --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
docker compose -f docker-compose.prod.yml up -d --no-build
```

`api.Dockerfile` 已声明 `ARG PIP_INDEX_URL`（默认官方 PyPI），`web.Dockerfile` 的 `npm ci` 会读取 `NPM_CONFIG_REGISTRY` 环境变量。若容器网络连 PyPI 官方源超时，优先切换国内源；仍不通则直接在有外网的机器预构建后导入镜像。

## 3. 环境变量配置（独立机器必改项）

```bash
cp .env.example .env
chmod 600 .env
```

| 变量 | 本地默认值 | 独立机器要求 |
|------|-----------|--------------|
| `APP_ENV` | `local` | 设为 `production`（或 `staging`）。非 local/test 环境会拒绝占位 `APP_SECRET_KEY` 与 `ALLOW_SEEDED_USERS=true`；局域网 CORS 放行还需按下一行的要求显式关闭 |
| `APP_SECRET_KEY` | 占位字符串 | `openssl rand -hex 32` 生成，至少 32 位且非占位 |
| `ALLOW_SEEDED_USERS` | `false` | 必须保持 `false`，通过真实管理员账号登录 |
| `PGVECTOR_IMAGE` | 本地别名 | 按第 2 节改为官方镜像或自建带 tag 镜像 |
| `POSTGRES_PASSWORD` | `ai_brain_password` | 必须更换；`DATABASE_URL` 同步修改，两者保持一致 |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | 默认弱密码 | 必须更换；compose 中 `OBJECT_STORAGE_ACCESS_KEY` / `SECRET_KEY` 会引用这两个变量 |
| `DATABASE_URL` / `REDIS_URL` | compose 服务名 | 保持 `postgresql://...@postgres:5432/ai_brain`、`redis://redis:6379/0`（容器内网 DNS），不要改为 localhost |
| `MODEL_GATEWAY_BASE_URL` / `MODEL_GATEWAY_API_KEY` | 空 | 填写 OpenAI 兼容网关与真实 Key；`VECTOR_DIMENSION` 必须与 embedding 模型维度一致 |
| `CORS_ORIGINS` | localhost | 仅在浏览器直连 8000 端口时需要填写真实前端 Origin；走 Web 同源代理时无需放开 |
| `CORS_ALLOW_LOCAL_NETWORK_ORIGINS` | `true` | 必须显式改为 `false`：`.env.example` 中该值是显式配置，会覆盖 `APP_ENV=production` 的默认关闭行为，不修改等于仍放行局域网 Origin |
| `UMI_APP_API_BASE_URL` | `http://localhost:8000` | **构建期变量，`web.Dockerfile` 未透传 build arg，运行时修改无效**；静态镜像通过 `web-static-server.mjs` 将 `/api/` 同源代理至 `API_PROXY_TARGET`，远程访问只需保证浏览器能访问 Web 服务即可 |
| `OBJECT_STORAGE_ENDPOINT` / `OBJECT_STORAGE_SECURE` | compose 默认 `http://minio:9000` / `false` | `.env.example` 中无这两项；仅在启用知识上传预签名 URL 时按第 4 节手动新增，设为不含路径的 HTTPS 子域名并令 `OBJECT_STORAGE_SECURE=true` |
| `FRONTEND_BASE_URL` / `DINGTALK_FRONTEND_BASE_URL` | 空 / `http://localhost:5173` | **必须改为浏览器实际访问地址**（如 `http://192.168.25.219:5173` 或 HTTPS 域名）。两者均用于拼接邀请邮件中的 `/set-password?token=...` 绝对链接；留空会回退到 `DINGTALK_FRONTEND_BASE_URL`，导致邮件发出 `localhost` 链接而设置密码失败。修改 `.env` 后必须 `docker compose -f docker-compose.prod.yml up -d --force-recreate api execution-worker` 重建容器，`restart` 不会重新注入 `env_file` 变更 |
| `DINGTALK_*` | 空 / localhost | 启用钉钉登录时配置真实 HTTPS 回调域名与 `DINGTALK_FRONTEND_BASE_URL`；不启用则保持 `DINGTALK_LOGIN_ENABLED=false` |
| `READINESS_*` | 空 / localhost | 发布门禁专用，按第 6 节填写；`READINESS_API_BASE_URL` / `READINESS_WEB_BASE_URL` 指向外部访问地址 |

生成密钥示例：

```bash
grep -q '^APP_SECRET_KEY=' .env \
  && sed -i "s|^APP_SECRET_KEY=.*|APP_SECRET_KEY=$(openssl rand -hex 32)|" .env
sed -i "s|^CORS_ALLOW_LOCAL_NETWORK_ORIGINS=.*|CORS_ALLOW_LOCAL_NETWORK_ORIGINS=false|" .env
```

## 4. 编排文件、网络与 HTTPS

### 使用生产编排

```bash
cd /opt/e-ai-brain
docker compose -f docker-compose.prod.yml config --quiet
docker compose -f docker-compose.prod.yml up -d --build
```

`docker-compose.prod.yml` 相对 `docker-compose.yml` 的变化：

- 6 个服务全部设置 `restart: unless-stopped`；
- `api`、`postgres`、`redis`、`minio` 配置容器健康检查，依赖关系使用 `condition: service_healthy`；`api` 的 `/health` 断言 `status == "ok"`（仅 HTTP 200 不足以识别 degraded）；`web` 与 `execution-worker` 仅检查 Up 状态；
- 全部服务配置 `json-file` 日志轮转（单文件 10 MB，最多 3 份），避免日志打满磁盘；
- 所有端口默认仅绑定 `127.0.0.1`，**PostgreSQL / Redis / MinIO 不直接暴露到局域网或公网**。

> **编排文件选择约定**：手动执行 `docker compose` 时统一使用 `-f docker-compose.prod.yml`；`scripts/release_smoke.sh` 等脚本内部调用 `docker compose` 且无法传 `-f`，运行前须设置 `COMPOSE_FILE=docker-compose.prod.yml`（见第 6 节）。

### 端口与防火墙

| 服务 | 容器端口 | 生产暴露方式 |
|------|---------|--------------|
| web | 5173 | 仅回环，由反向代理对外提供 80/443 |
| api | 8000 | 仅回环，由 Web 同源代理 `/api/` 转发 |
| postgres | 5432 | 仅回环，不对外 |
| redis | 6379 | 仅回环，不对外 |
| minio | 9000 / 9001 | 仅回环，不对外（见下方预签名 URL 说明） |

```bash
# ufw 示例：只开放 SSH、HTTP、HTTPS
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

如团队需要直连 MinIO Console 或数据库做运维，请通过 SSH 隧道转发，不要直接放开端口。

### 反向代理与 TLS（Nginx 示例）

```nginx
server {
    listen 80;
    server_name ai-brain.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name ai-brain.example.com;

    ssl_certificate     /etc/letsencrypt/live/ai-brain.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/ai-brain.example.com/privkey.pem;

    client_max_body_size 60m;   # 需大于 KNOWLEDGE_UPLOAD_MAX_BYTES (默认 50 MB)

    location / {
        proxy_pass http://127.0.0.1:5173;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
    }
}
```

证书可用 Let's Encrypt 或企业内网 CA。钉钉登录生产回调必须使用固定 HTTPS 域名，且与 `DINGTALK_REDIRECT_URI` / `DINGTALK_BIND_REDIRECT_URI` 完全一致。

> **知识上传预签名 URL 注意**：compose 默认把 `OBJECT_STORAGE_ENDPOINT` 设为 `http://minio:9000`（容器内网地址），浏览器无法直接访问 MinIO 预签名链接。若启用知识中心大文件上传，按以下步骤配置：
>
> 1. 在 `.env` 中新增（两个编排文件均已支持用环境变量覆盖默认值；**endpoint 不能包含路径**，否则 `minio-py` 会抛 `ValueError: path in endpoint is not allowed`，例如 `https://ai-brain.example.com/minio` 是错的）：
>
>    ```bash
>    OBJECT_STORAGE_ENDPOINT=https://minio.ai-brain.example.com
>    OBJECT_STORAGE_SECURE=true
>    ```
>
> 2. 为 `minio.ai-brain.example.com` 单独配置 HTTPS 反向代理与浏览器跨域放行（证书可用 Let's Encrypt 或企业内网 CA）：
>
>    ```nginx
>    server {
>        listen 443 ssl http2;
>        server_name minio.ai-brain.example.com;
>        ssl_certificate     /etc/letsencrypt/live/minio.ai-brain.example.com/fullchain.pem;
>        ssl_certificate_key /etc/letsencrypt/live/minio.ai-brain.example.com/privkey.pem;
>        client_max_body_size 60m;
>
>        add_header Access-Control-Allow-Origin "https://ai-brain.example.com" always;
>        add_header Access-Control-Allow-Methods "GET, PUT, HEAD, OPTIONS" always;
>        add_header Access-Control-Allow-Headers "Authorization, Content-Type, x-amz-content-sha256, x-amz-date" always;
>        add_header Access-Control-Expose-Headers "ETag" always;
>
>        location / {
>            if ($request_method = OPTIONS) { return 204; }
>            proxy_pass http://127.0.0.1:9000;
>            proxy_set_header Host $host;
>            proxy_set_header X-Real-IP $remote_addr;
>            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
>            proxy_set_header X-Forwarded-Proto $scheme;
>        }
>    }
>    ```
>
> 3. **API 容器本身也必须能访问该公网域名**：`minio-py` 生成预签名 URL 前会向该 endpoint 请求 bucket location，服务端上传/读取也走同一地址。请确保 DNS 指向本机、容器到 443 端口可达；若容器无法经公网回环，可在 `docker-compose.prod.yml` 的 `api` 服务下增加 `extra_hosts: ["minio.ai-brain.example.com:host-gateway"]` 使请求经 Docker 网桥进入本机 Nginx。

## 5. 启动与六服务验收

```bash
cd /opt/e-ai-brain
docker compose -f docker-compose.prod.yml config --quiet
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
```

逐项确认 6 个服务均处于 `Up`；其中 `api`、`postgres`、`redis`、`minio` 已配置健康检查并应显示 `healthy`，`web` 与 `execution-worker` 通过 Up 状态、日志和页面响应确认。若 `.env` 改过 `POSTGRES_USER` / `POSTGRES_DB`，请将下表中的 `ai_brain` 替换为实际值：

| 服务 | 验证命令 | 预期 |
|------|---------|------|
| postgres | `docker compose -f docker-compose.prod.yml exec postgres psql -U ai_brain -d ai_brain -c "select extname from pg_extension where extname in ('vector', 'pgcrypto');"` | 返回 `vector`、`pgcrypto` |
| redis | `docker compose -f docker-compose.prod.yml exec redis redis-cli ping` | `PONG` |
| api | `curl --noproxy '*' -s http://127.0.0.1:8000/health` | `status=ok`，`postgres=ok`、`redis=ok`，含 `trace_id` |
| execution-worker | `docker compose -f docker-compose.prod.yml logs --tail=50 execution-worker` | 无 traceback、无反复连接报错 |
| minio | `curl --noproxy '*' -sf http://127.0.0.1:9000/minio/health/live` | 返回 200（空响应体） |
| web | `curl --noproxy '*' -fsS http://127.0.0.1:5173/ \| grep -F -e '<div id="root"></div>' -e '<title>IT AI Brain</title>'` | 返回 HTML 且含根节点与产品标题 |

再核对迁移账本与例外索引（与本地 runbook 一致）：

```bash
docker compose -f docker-compose.prod.yml exec postgres psql -U ai_brain -d ai_brain \
  -c "select count(*) from app_schema_migrations;"
docker compose -f docker-compose.prod.yml exec postgres psql -U ai_brain -d ai_brain \
  -c "select indexrelid::regclass, indisvalid, indisready from pg_index where indrelid::regclass::text like 'rd_%' and indisvalid = false;"
```

第二条查询应无无效索引；`121_requirement_driven_rd_cutover.sql` 不得由 API 启动自动执行。迁移边界回归测试见 [部署流程](deployment.md#数据库迁移执行边界)。

## 6. 首次部署最小验收 vs 发布门禁

`scripts/release_smoke.sh` 是**已配置环境的发布门禁**，不是首次空库部署脚本：它会无条件校验 active/default 模型网关、GitLab MR preview 与 snapshot，并需要真实的 `READINESS_GITLAB_REPOSITORY_ID`、`READINESS_GITLAB_MR_IID`、`READINESS_REQUIREMENT_ID`、`READINESS_TECHNICAL_SOLUTION_TASK_ID`。全新空库没有这些业务数据时必然失败。

### 首次部署最小验收（空库）

1. 按第 5 节确认 6 服务、健康检查、扩展和迁移账本正常；
2. **设置首个管理员密码**：空库迁移会写入种子用户 `admin@example.com`（`id=user_admin`），但 `APP_ENV=production` 下默认密码 `admin123` 被登录接口显式拒绝（`DEFAULT_CREDENTIALS_DISABLED`），也没有 CLI 初始化命令。首次部署需在数据库中把 `password_hash` 更新为自定义强密码的 PBKDF2 哈希（与 `apps/api/app/core/security.py:hash_password` 同算法，210000 次迭代，`pbkdf2_sha256$210000$<salt>$<base64url>`），例如：

   ```bash
   # 在能运行 apps/api 的环境生成哈希（密码需含大小写字母、数字、特殊字符且 >= 8 位）
   cd apps/api && PYTHONPATH=. .venv/bin/python -c 'from app.core.security import hash_password; print(hash_password("<强密码>"))'

   # 通过 stdin 传入 SQL，避免哈希中的 $ 被 shell 展开
   printf "UPDATE users SET password_hash = '<生成的哈希>' WHERE id = 'user_admin';\n" \
     | docker compose -f docker-compose.prod.yml exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"
   ```

   之后通过 `POST /api/auth/login-challenge` 获取数学挑战，用 `POST /api/auth/login` 以 `admin@example.com` + 新密码登录获取 Bearer Token（`ALLOW_SEEDED_USERS=false` 下默认密码不可用）；
3. 调用 `GET /api/system/model-gateway-configs` 确认模型网关配置可查且 API Key 不回显；
4. 浏览器访问 `https://<域名>`，确认登录页与工作台非空渲染、无控制台错误；
5. 创建产品、绑定 Git 资源与模型网关配置，并产生一条最小业务数据（需求 / 技术方案 / MR）供后续门禁使用。

### 已配置环境发布门禁

```bash
COMPOSE_FILE=docker-compose.prod.yml \
READINESS_API_BASE_URL=https://<域名> \
READINESS_WEB_BASE_URL=https://<域名> \
READINESS_BEARER_TOKEN=<真实管理员-bearer-token> \
READINESS_GITLAB_REPOSITORY_ID=<repository_id> \
READINESS_GITLAB_MR_IID=<mr_iid> \
READINESS_REQUIREMENT_ID=<requirement_id> \
READINESS_TECHNICAL_SOLUTION_TASK_ID=<technical_solution_task_id> \
./scripts/release_smoke.sh
```

> ⚠️ **必须先设置 `COMPOSE_FILE=docker-compose.prod.yml`**：`release_smoke.sh` 默认带 `--rebuild`，会执行 `docker compose up -d --build` 重建当前栈；未设置该变量时会套用默认 `docker-compose.yml`，把生产编排静默降级为本地编排（端口绑到 `0.0.0.0`、无 `restart` 与 `healthcheck`）。若改用 `scripts/production_readiness_check.py`，同样需要设置 `COMPOSE_FILE` 或省略 `--rebuild` 手动重建生产编排。

门禁通过 `docker compose exec` 检查 PostgreSQL/Redis；任一检查失败不得宣称环境可发布。浏览器 smoke 使用 Chrome 访问 HTTPS 域名，企业内网 CA 证书需先安装到主机信任库。

## 7. 备份与恢复

Redis 不作为长期事实来源；需要持久化的是 PostgreSQL 数据卷与 MinIO 数据卷。

### 每日备份脚本

在 `/opt/e-ai-brain/scripts/backup.sh` 放置：

```bash
#!/usr/bin/env bash
set -euo pipefail

cd /opt/e-ai-brain
# cron 环境不加载 .env；定点读取所需键，避免整文件 source 时特殊字符引发解析错误
env_get() {
  { grep -m1 "^$1=" .env || true; } \
    | cut -d= -f2- | tr -d '\r' \
    | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}
PG_USER="$(env_get POSTGRES_USER)"
PG_DB="$(env_get POSTGRES_DB)"
: "${PG_USER:=ai_brain}"
: "${PG_DB:=ai_brain}"
COMPOSE=(docker compose -f docker-compose.prod.yml)
MINIO_VOLUME="e-ai-brain_minio_data"
STAMP="$(date +%Y%m%d-%H%M%S)"
DEST="/var/backups/e-ai-brain"
mkdir -p "$DEST"

# 1) PostgreSQL 自定义格式备份（含 pgvector 表）
"${COMPOSE[@]}" exec -T postgres pg_dump -U "$PG_USER" -d "$PG_DB" -Fc \
  > "$DEST/${PG_DB}_${STAMP}.dump"

# 2) MinIO 数据卷备份：MinIO 镜像内没有 tar，用临时 alpine 容器挂载命名卷
#    备份期间避免上传，或先执行 "${COMPOSE[@]}" stop minio
docker run --rm \
  -v "${MINIO_VOLUME}:/data:ro" \
  -v "${DEST}:/backup" \
  alpine:3.20 \
  tar czf "/backup/minio_${STAMP}.tar.gz" -C /data .

# 3) 保留最近 14 天
find "$DEST" -maxdepth 1 -type f -mtime +14 -delete
```

创建备份目录、日志文件并配置定时任务（cron 以 `ai_brain` 用户运行，日志与备份目录必须可写）：

```bash
sudo mkdir -p /var/backups/e-ai-brain
sudo chown ai_brain:ai_brain /var/backups/e-ai-brain
sudo touch /var/log/e-ai-brain-backup.log
sudo chown ai_brain:ai_brain /var/log/e-ai-brain-backup.log

sudo chmod +x /opt/e-ai-brain/scripts/backup.sh
# 每日 02:30 执行
echo '30 2 * * * ai_brain /opt/e-ai-brain/scripts/backup.sh >> /var/log/e-ai-brain-backup.log 2>&1' \
  | sudo tee /etc/cron.d/e-ai-brain-backup
sudo chmod 644 /etc/cron.d/e-ai-brain-backup
```

备份文件应定期同步到异机或对象存储，并加密保存。RPO 目标见 [故障响应](incident-response.md#rto--rpo-目标)。

### 恢复演练与正式恢复

在隔离环境演练（不要直接在生产库上试恢复）。下方 `env_get` 与备份脚本相同，用于从 `.env` 定点读取配置，不依赖外部环境变量：

```bash
cd /opt/e-ai-brain
env_get() {
  { grep -m1 "^$1=" .env || true; } \
    | cut -d= -f2- | tr -d '\r' \
    | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}
PG_IMAGE="$(env_get PGVECTOR_IMAGE)"
: "${PG_IMAGE:=pgvector/pgvector:0.8.2-pg18-trixie}"
PG_USER="$(env_get POSTGRES_USER)"
: "${PG_USER:=ai_brain}"
PG_DB="$(env_get POSTGRES_DB)"
: "${PG_DB:=ai_brain}"

# 创建隔离恢复库（同机临时实例，仅回环端口 15432，避免冲突与外露）
docker run -d --name ai-brain-restore-test -p 127.0.0.1:15432:5432 \
  -e POSTGRES_DB="$PG_DB" -e POSTGRES_USER="$PG_USER" -e POSTGRES_PASSWORD=<test-password> \
  "$PG_IMAGE"

# 等待临时实例完成初始化（新容器启动即 exec 会连接失败）
for _ in $(seq 1 30); do
  docker exec ai-brain-restore-test pg_isready -U "$PG_USER" -d "$PG_DB" >/dev/null 2>&1 && break
  sleep 1
done

# 恢复备份
docker exec -i ai-brain-restore-test pg_restore -U "$PG_USER" -d "$PG_DB" --clean --if-exists \
  < "/var/backups/e-ai-brain/${PG_DB}_<timestamp>.dump"

# 校验扩展、pgvector 余弦检索与审计事件
docker exec ai-brain-restore-test psql -U "$PG_USER" -d "$PG_DB" \
  -c "select extname from pg_extension where extname in ('vector','pgcrypto');" \
  -c "select id, embedding <=> (select embedding from knowledge_chunks where embedding is not null limit 1) as distance from knowledge_chunks where embedding is not null limit 5;" \
  -c "select ai_task_id, subject, event_type, created_at from audit_events order by created_at desc limit 5;"

# 演练结束清理
docker rm -f ai-brain-restore-test
```

> pgvector 余弦检索校验要求备份中至少存在一条 `knowledge_chunks.embedding IS NOT NULL` 的记录；空知识库时该查询返回 0 行，只能证明扩展与表结构可用，不构成向量检索验证。演练时请先导入至少一条含 embedding 的知识文档再备份。

正式恢复前须停止 `api`、`execution-worker`、`web` 与 `minio`，避免写入冲突：

```bash
cd /opt/e-ai-brain
# 同样用 env_get 从 .env 读取 PG_USER / PG_DB
env_get() {
  { grep -m1 "^$1=" .env || true; } \
    | cut -d= -f2- | tr -d '\r' \
    | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}
PG_USER="$(env_get POSTGRES_USER)"
PG_DB="$(env_get POSTGRES_DB)"
: "${PG_USER:=ai_brain}"
: "${PG_DB:=ai_brain}"

docker compose -f docker-compose.prod.yml stop api execution-worker web minio

# 确认并终止残留业务连接，避免 pg_restore --clean 被阻塞
docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U "$PG_USER" -d postgres \
  -c "select pid, usename, state from pg_stat_activity where datname = '$PG_DB' and pid <> pg_backend_pid();"
docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U "$PG_USER" -d postgres \
  -c "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$PG_DB' and pid <> pg_backend_pid();"

# 恢复 PostgreSQL（postgres 与 redis 保持运行）
docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_restore -U "$PG_USER" -d "$PG_DB" --clean --if-exists \
  < "/var/backups/e-ai-brain/${PG_DB}_<timestamp>.dump"

# 按需恢复对象存储（minio 已停止，先清空卷再解压）
docker run --rm \
  -v e-ai-brain_minio_data:/data \
  -v /var/backups/e-ai-brain:/backup:ro \
  alpine:3.20 \
  sh -c 'find /data -mindepth 1 -delete && tar xzf /backup/minio_<timestamp>.tar.gz -C /data'

# 若 Redis 中残留旧队列或缓存，可在停写窗口清空后再启动服务
# docker compose -f docker-compose.prod.yml exec -T redis redis-cli flushdb
docker compose -f docker-compose.prod.yml start minio api execution-worker web
```

恢复后必须验证：知识检索 smoke test（pgvector 可用）、按 `ai_task_id` 与 `subject` 查询 `audit_events`、核心列表接口与真实页面非空渲染。门禁清单见 [部署流程](deployment.md#备份恢复门禁)。

## 8. 日常运维：升级、回滚、自启、日志

### 升级

1. 备份数据库与 MinIO 数据卷；
2. 拉取源码或切换镜像 tag，阅读新增 `apps/api/app/db/migrations/*.sql` 与 `docs/changelog.md`；
3. 执行 `docker compose -f docker-compose.prod.yml up -d --build`（普通 additive 迁移由 API entrypoint 自动执行，详见本地 runbook）；
4. 按第 5 节与第 6 节验收；检查 API 日志无 compatibility index 错误。

### 回滚

1. **优先回滚应用版本，避免直接回滚数据库结构**：切回上一版本代码/镜像并重启；
2. 若迁移不可逆，使用已验证备份按第 7 节恢复，并记录数据影响范围；
3. 严禁通过 `docker compose down -v` 删除数据卷规避迁移问题；
4. 回滚后复验 `/health`、扩展、Redis、模型网关、GitLab 只读链路和审计查询，并记录故障报告（模板见 [故障响应](incident-response.md#故障报告模板)）。

### 开机自启与日志

`docker-compose.prod.yml` 已设置 `restart: unless-stopped`，Docker 服务开机自启后容器会自动拉起：

```bash
sudo systemctl enable --now docker
docker compose -f docker-compose.prod.yml ps
```

日志轮转已配置在编排文件中；如需集中采集，将容器 stdout 接入主机 rsyslog / Vector / Prometheus + Grafana（当前 v1 监控架构与告警阈值见 [监控配置](monitoring.md)）。

## 9. 安全加固清单

- [ ] `APP_ENV=production`、`ALLOW_SEEDED_USERS=false`、`APP_SECRET_KEY` 为 32 位以上随机值。
- [ ] `POSTGRES_PASSWORD`、`MINIO_ROOT_PASSWORD` 已替换默认值；`.env` 权限 `600`，不入库、不进日志。
- [ ] 仅开放 80/443（及受控 SSH），数据库、Redis、MinIO 端口仅绑定 `127.0.0.1`。
- [ ] 全站 HTTPS，钉钉回调使用固定 HTTPS 域名；生产未开启 `CORS_ALLOW_LOCAL_NETWORK_ORIGINS`。
- [ ] 模型网关与 GitLab 只读凭据不出现在 API 响应、执行器输入或日志中。
- [ ] 备份文件加密并异地保存，定期演练恢复；明确回滚负责人与审批人。
- [ ] 定期轮换 `APP_SECRET_KEY`、模型 API Key、GitLab 凭据与数据库密码。

## 10. 常见问题

| 现象 | 原因 | 解决方案 |
|------|------|----------|
| `pull access denied for e-ai-brain-postgres-pgvector` | `.env` 沿用了本地镜像别名 | 按第 2 节改用官方镜像或构建同 tag 镜像 |
| `APP_SECRET_KEY` 启动失败 | 非 local/test 环境禁止占位密钥 | 生成 32 位以上随机密钥并重启 API |
| 前端登录页能打开但接口跨域失败 | 浏览器直连 8000 且 `CORS_ORIGINS` 未包含访问域名 | 通过 Web 同源代理访问，或显式配置 `CORS_ORIGINS` |
| 知识上传预签名 URL 无法访问 | `OBJECT_STORAGE_ENDPOINT` 为容器内网名 `minio:9000`，或误带 `/minio` 路径 | 按第 4 节设为不含路径的独立 HTTPS 子域名，配置 Nginx 反代/CORS，并确保 API 容器可达 |
| `ValueError: path in endpoint is not allowed` | `OBJECT_STORAGE_ENDPOINT` 包含了路径（如 `https://域名/minio`） | `minio-py` 只接受 host[:port]，改用独立子域名 |
| `release_smoke.sh` 首次部署失败 | 空库无 GitLab MR / 需求 / 技术方案 ID，也未配置模型网关 | 先执行第 6 节「首次部署最小验收」，再跑发布门禁 |
| 容器重启后数据丢失 | 使用了 `down -v` 或换了数据卷名/项目名 | 手动命令统一带 `-f docker-compose.prod.yml`，脚本前设置 `COMPOSE_FILE=docker-compose.prod.yml`；两个编排均固定 `name: e-ai-brain`，禁用 `down -v` |
| MinIO 备份脚本报 `tar: not found` | 误在 MinIO 容器内直接调用 `tar`（该镜像不含 tar） | 按第 7 节用临时 `alpine:3.20` 容器挂载 `e-ai-brain_minio_data` 卷打包 |
| cron 备份无文件生成 | `/var/backups/e-ai-brain` 或 `/var/log/e-ai-brain-backup.log` 无 `ai_brain` 写权限，或 `.env` 中数据库账号/库名与备份脚本不一致 | 按第 7 节创建目录与日志文件并 `chown ai_brain:ai_brain`，检查 `/var/log/e-ai-brain-backup.log` 报错 |
| 磁盘持续增长 | 日志或备份未清理 | 检查编排的 `logging` 轮转选项与备份保留策略 |
| Postgres 报 `in 18+, these Docker images are configured to store database data in a format...` | 官方 PG18 镜像默认 `PGDATA=/var/lib/postgresql/18/docker`，与 compose 数据卷挂载点不一致 | 确认 compose 中 postgres 已显式设置 `PGDATA: /var/lib/postgresql/data` |
| `npm ci` 报 `EUSAGE: package.json and package-lock.json are not in sync` | lock 文件与 package.json 不同步 | 在 `apps/web` 执行 `npm install --package-lock-only` 更新 lock 后重新构建 |
| Docker 构建时 `pip`/`files.pythonhosted.org` 读超时 | 容器内无法直连 PyPI 官方源 | 按第 2 节用 `--build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple` 构建 |
| 生产环境用 `admin@example.com / admin123` 登录报 `DEFAULT_CREDENTIALS_DISABLED` | 非 local/test 环境禁用种子默认密码 | 按第 6 节先在 `users` 表更新 `user_admin` 的 `password_hash` |
| 新建用户邀请邮件里的设置密码链接是 `http://localhost:5173/...`，点击报「设置密码链接无效或已过期」 | `FRONTEND_BASE_URL` 留空，回退到 `.env.example` 的 `DINGTALK_FRONTEND_BASE_URL=http://localhost:5173` | 按第 3 节把 `FRONTEND_BASE_URL` 与 `DINGTALK_FRONTEND_BASE_URL` 改为真实前端地址，再 `up -d --force-recreate api execution-worker`；之后在页面重新邀请（重新邀请会使同一用户旧 token 失效） |

## 附录 A：实际部署实例 —— 局域网 Mac mini（192.168.25.219）

记录 2026-12-24 将本平台部署到局域网 Mac mini 的实例参数、业务配置同步与验收结果，供后续运维和复现参考。所有密码、密钥与授权码均不落文档。

### A.1 主机与基础环境

| 项 | 实际值 |
|---|---|
| 主机 / SSH | Mac mini，`admin@192.168.25.219`（开发机公钥已免密放行） |
| 系统 / 架构 | macOS 26.5.1，Apple Silicon（arm64），24 GB 内存，部署时剩余磁盘约 393 GB |
| 容器运行时 | Docker Desktop 29.10.2（`/Applications/Docker.app`），`linux/arm64` |
| 镜像加速 | `~/.docker/daemon.json`：`https://docker.m.daocloud.io`、`https://registry.cn-hangzhou.aliyuncs.com` |
| CLI 路径 | `~/.zshrc` 追加 `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"`；非登录 SSH 需显式 `export PATH=...` |
| 部署目录 / 编排 | `~/e-ai-brain`（由 `e-ai-brain-deploy-20261224.tar.gz` 解压），使用 `docker-compose.prod.yml` |
| 网络限制 | Docker Hub、GitHub 不可达，PyPI 官方源超时；PyPI 走阿里云镜像，npm 默认源可用 |
| 同机服务 | LM Studio `127.0.0.1:1234`，与本项目端口不冲突 |

### A.2 端口与访问方式

| 服务 | 端口绑定 | 说明 |
|---|---|---|
| web | `0.0.0.0:5173` | 局域网访问 `http://192.168.25.219:5173`，同源代理 `/api/` → API |
| api | `127.0.0.1:8000` | 仅本机 |
| postgres / redis / minio | `127.0.0.1:5432` / `6379` / `9000-9001` | 仅本机，不暴露到局域网 |

当前未配置 HTTPS / Nginx 反代，仅适合可信局域网使用。实例编排相对仓库基线仅把 `web` 端口从 `127.0.0.1:5173:5173` 改为 `5173:5173`；`postgres` 的 `PGDATA: /var/lib/postgresql/data` 已合入仓库两个 compose。

### A.3 镜像与构建

- `pgvector/pgvector:0.8.2-pg18-trixie`、`redis:7-alpine`、`python:3.11-slim`、`node:22-alpine`、`alpine:3.20` 由加速源拉取；
- `minio/minio:RELEASE.2025-09-07T16-13-09Z` 被加速源拒绝，从同架构开发机 `docker save | gzip | ssh ... docker load` 导入；
- `e-ai-brain-api:latest`、`e-ai-brain-web:latest` 在目标机构建，命令：

```bash
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
cd ~/e-ai-brain
docker compose -f docker-compose.prod.yml build \
  --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
```

### A.4 `.env` 实例配置（脱敏）

`.env` 权限 `600`，密钥为随机生成值，不记录于文档。

| 键 | 实例值 / 说明 |
|---|---|
| `APP_ENV` / `ALLOW_SEEDED_USERS` | `production` / `false` |
| `APP_SECRET_KEY` | 32 字节随机值 |
| `PERSISTENCE_MODE` / `PGVECTOR_IMAGE` | `postgres` / `pgvector/pgvector:0.8.2-pg18-trixie`（官方镜像） |
| `POSTGRES_DB` / `POSTGRES_USER` | `ai_brain` / `ai_brain`；`POSTGRES_PASSWORD` 为随机值，`DATABASE_URL` 内密码须与其一致 |
| `MINIO_ROOT_USER` | `ai_brain_minio`；`MINIO_ROOT_PASSWORD` 为随机值 |
| `REDIS_URL` | `redis://redis:6379/0` |
| `CORS_ORIGINS` | `http://192.168.25.219:5173` |
| `CORS_ALLOW_LOCAL_NETWORK_ORIGINS` | `true`（沿用示例值，生产收敛时改 `false`） |
| `FRONTEND_BASE_URL` / `DINGTALK_FRONTEND_BASE_URL` | 均为 `http://192.168.25.219:5173` |
| `MODEL_GATEWAY_BASE_URL` | `http://host.docker.internal:1234/v1`（`.env` 兜底，容器内访问宿主机 LM Studio） |
| `MODEL_GATEWAY_DEFAULT_CHAT_MODEL` / `MODEL_GATEWAY_DEFAULT_EMBEDDING_MODEL` | `qwen3.5-4b` / `text-embedding-nomic-embed-text-v1.5` |
| `VECTOR_DIMENSION` | `768` |
| `DINGTALK_LOGIN_ENABLED` | `false` |
| `READINESS_API_BASE_URL` / `READINESS_WEB_BASE_URL` | `http://192.168.25.219:5173`；其余 `READINESS_*` 业务 ID 留空（空库不跑发布门禁） |

### A.5 数据库初始化与从开发机同步的业务配置

| 内容 | 位置 | 说明 |
|---|---|---|
| 管理员账号 | `users` 表 `user_admin` | 登录账号 `admin@example.com`，生产禁用 `admin123`，已在表中更新 `password_hash` 并验证登录（密码不落文档） |
| 系统邮件账号 | `system_settings.system_admin_email` | 从开发机原样同步：管理员邮箱与发件人 `it-ai-admin@zuiqingfeng.com`，SMTP `smtp.qiye.aliyun.com:465` SSL，启用发信，测试收件人 `lzke@zuiqingfeng.com`；授权码经管道传输、不落盘 |
| AI 能力配置 | `model_gateway_configs`(1)、`ai_agents`(5)、`ai_skills`(8) | 从开发机原样同步，业务列与时间戳校验和一致 |

**模型网关优先级**：DB 中 `is_default=true` 且 `status=active` 的网关记录优先于 `.env` 的 `MODEL_GATEWAY_*`。同步后实际生效的是 Sub2API `http://192.168.25.186:8080/v1`（`codex-auto-review`，`embedding_connection_mode=disabled`），因此 `/health` 显示 `embedding_gateway=disabled`。知识库向量化前需调整该默认网关的 embedding 配置或停用该记录以回退 `.env` 的 LM Studio 设置（注意 LM Studio 一次只能加载一个模型）。

### A.6 验收结果（2026-12-24）

- 6 服务：`api` / `postgres` / `redis` / `minio` 为 `Up (healthy)`，`execution-worker` / `web` 为 `Up`；
- `/health`：`status=ok`，`postgres=ok`、`redis=ok`、`model_gateway=configured`、`embedding_gateway=disabled`；
- PostgreSQL：`vector`、`pgcrypto` 扩展存在，`app_schema_migrations` 132 条已执行；MinIO `/minio/health/live` 返回 200；
- Web：`http://192.168.25.219:5173` 返回 `<title>IT AI Brain</title>` 与 `<div id="root"></div>`；管理员登录通过；
- AI 能力 API：`/api/system/ai-skills` total=8、`/api/system/ai-agents` total=5、`/api/system/model-gateway-configs` total=1；
- 邀请邮件链接：容器内 `password_setup_link()` 返回 `http://192.168.25.219:5173/set-password?token=...`。
- 2026-12-24 登录标记上线：`138_user_login_markers.sql` 已在实例执行，用户表新增 `last_login_at`、`last_login_method`，用户管理页新增「最近登录」列（未登录显示「从未登录」），每次登录成功写入 `auth.login.succeeded` 审计；`api` / `web` 镜像已重建，`/api/users` 已返回新字段。

### A.7 实例运维命令与待办

```bash
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
cd ~/e-ai-brain

docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs --tail=100 api execution-worker
# 修改 .env 后必须重建容器，restart 不会重新注入 env_file 变更
docker compose -f docker-compose.prod.yml up -d --force-recreate api execution-worker
docker compose -f docker-compose.prod.yml stop
docker compose -f docker-compose.prod.yml start
```

待办：补 HTTPS 反代；将 `CORS_ALLOW_LOCAL_NETWORK_ORIGINS` 收敛为 `false`；调整默认网关 embedding 配置；按第 7 节配置每日 cron 备份与恢复演练；应用镜像改用固定日期 tag 以便版本追溯。

---
最后更新: 2026-12-24
