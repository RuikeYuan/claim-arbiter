#!/usr/bin/env bash
# 国内云服务器（阿里云 / 腾讯云等，Ubuntu 22.04+ 或 Debian 12+）一键安装并启动操作台。
# 在代码目录里以 root 运行：sudo bash deploy/install.sh
# 可重复运行：已装好的步骤会跳过；更新代码后再运行一次即重新构建并重启。
#
# 可选环境变量：
#   REGISTRY_MIRROR  Docker 镜像加速地址，多个用逗号分隔（阿里云用户可填控制台「容器镜像服务 → 镜像加速器」里的专属地址）
#   PIP_INDEX        pip 源，默认清华源
#   PORT             对外端口，默认 8765
set -euo pipefail

cd "$(dirname "$0")/.."
PORT="${PORT:-8765}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
DEFAULT_MIRRORS="https://mirror.ccs.tencentyun.com,https://docker.m.daocloud.io,https://docker.1ms.run"
REGISTRY_MIRROR="${REGISTRY_MIRROR:-$DEFAULT_MIRRORS}"

say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m错误：%s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "请用 root 运行：sudo bash deploy/install.sh"
[ -f Dockerfile ] && [ -d duozhi ] || die "请在代码目录（含 Dockerfile 的目录）里运行"

# 1. Docker
if ! command -v docker >/dev/null 2>&1; then
  say "安装 Docker（阿里云镜像源）"
  curl -fsSL https://get.docker.com -o /tmp/get-docker.sh || die "下载 Docker 安装脚本失败，请检查服务器能否访问外网"
  sh /tmp/get-docker.sh --mirror Aliyun
fi
docker compose version >/dev/null 2>&1 || die "缺少 docker compose 插件，请安装 docker-compose-plugin 后重试"

# 2. 镜像加速：国内服务器直连 Docker Hub 基本拉不动
if [ ! -f /etc/docker/daemon.json ] || ! grep -q registry-mirrors /etc/docker/daemon.json; then
  say "配置 Docker 镜像加速：$REGISTRY_MIRROR"
  mkdir -p /etc/docker
  mirrors=$(printf '"%s",' $(echo "$REGISTRY_MIRROR" | tr ',' ' ') | sed 's/,$//')
  if [ -f /etc/docker/daemon.json ] && [ -s /etc/docker/daemon.json ]; then
    cp /etc/docker/daemon.json /etc/docker/daemon.json.bak
    echo "已有 /etc/docker/daemon.json，已备份为 daemon.json.bak 并覆盖"
  fi
  printf '{\n  "registry-mirrors": [%s]\n}\n' "$mirrors" > /etc/docker/daemon.json
  systemctl daemon-reload
  systemctl restart docker
fi
systemctl enable --now docker >/dev/null 2>&1 || true

# 3. .env.local：访问密码必填；模型 Key 可以现在填，也可以启动后在网页「模型配置」里填
touch .env.local
chmod 600 .env.local
if ! grep -q '^DUOZHI_CONSOLE_PASSWORD=.\+' .env.local; then
  say "设置网页访问密码（对外开放必须有密码，否则任何人都能用你的 Key）"
  while :; do
    read -rsp "访问密码（至少 8 位）：" pw; echo
    [ "${#pw}" -ge 8 ] && break
    echo "太短了，再输一次"
  done
  sed -i '/^DUOZHI_CONSOLE_PASSWORD=/d' .env.local
  echo "DUOZHI_CONSOLE_PASSWORD=$pw" >> .env.local
fi
if ! grep -q '^DUOZHI_\(LLM_API_KEY\|KEY_[A-Z]*\)=.\+' .env.local; then
  read -rsp "DeepSeek API Key（直接回车跳过，稍后在网页「模型配置」里填任意厂商的 Key）：" key; echo
  if [ -n "$key" ]; then
    {
      echo "DUOZHI_LLM_BASE_URL=https://api.deepseek.com"
      echo "DUOZHI_LLM_MODEL=deepseek-flash"
      echo "DUOZHI_LLM_API_KEY=$key"
      echo 'DUOZHI_LLM_EXTRA={"thinking":{"type":"disabled"}}'
      echo 'DUOZHI_ADVOCATE_EXTRA={"thinking":{"type":"enabled"}}'
      echo 'DUOZHI_CHECKER_EXTRA={"thinking":{"type":"enabled"}}'
      echo 'DUOZHI_ARBITER_EXTRA={"thinking":{"type":"enabled"}}'
      echo 'DUOZHI_REVIEWER_EXTRA={"thinking":{"type":"enabled"}}'
      echo "DUOZHI_LLM_CONCURRENCY=12"
    } >> .env.local
  fi
fi
mkdir -p data runs cache

# 4. 构建并启动
say "构建镜像并启动（首次约 3–5 分钟）"
sed -i "s/^\(\s*-\s*\)\"[0-9]*:8765\"/\1\"$PORT:8765\"/" docker-compose.yml
PIP_INDEX="$PIP_INDEX" docker compose up -d --build

say "等待服务就绪"
for _ in $(seq 1 30); do
  st=$(docker inspect -f '{{.State.Health.Status}}' claim-arbiter 2>/dev/null || echo starting)
  [ "$st" = healthy ] && break
  sleep 5
done
[ "$st" = healthy ] || { docker compose logs --tail 40; die "服务未就绪（状态：$st），日志见上"; }

ip=$(curl -fsS --max-time 5 https://ifconfig.me 2>/dev/null || curl -fsS --max-time 5 https://ip.3322.net 2>/dev/null || hostname -I | awk '{print $1}')
say "部署完成"
cat <<EOF
  访问地址：http://$ip:$PORT
  用户名随便填，密码为刚设置的访问密码
  如果打不开：到云控制台的「安全组 / 防火墙」放行 TCP $PORT 端口

  查看日志：docker compose logs -f
  停止服务：docker compose down
  更新代码：上传新压缩包解压覆盖后，再运行 sudo bash deploy/install.sh
EOF
