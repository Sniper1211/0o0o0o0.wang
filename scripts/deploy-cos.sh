#!/usr/bin/env bash
# 把 public/ 同步到腾讯云 COS（静态网站）。
# 幂等：重复执行结果一致；--delete 会删掉远端多余文件。
#
# 用法：
#   cp .env.example .env   # 填 SECRET_ID / SECRET_KEY / COS_BUCKET / COS_REGION
#   ./scripts/deploy-cos.sh            # 真上传
#   ./scripts/deploy-cos.sh --dry-run  # 只看会改什么
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DRY=""
[[ "${1:-}" == "--dry-run" ]] && DRY="--dry-run"

# --- 凭据来源，优先级从低到高：本机配置 → 项目 .env → 已存在的环境变量 ---
# 1) 本机私密配置（推荐，不放在仓库目录里，权限 600）
CONF="${TENCENT_CONF:-$HOME/.config/tencent/0o0o0o0.ini}"
if [[ -f "$CONF" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$CONF"
  set +a
fi
# 2) 项目 .env（已在 .gitignore 里）
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

missing=()
for v in SECRET_ID SECRET_KEY COS_BUCKET COS_REGION; do
  [[ -z "${!v:-}" ]] && missing+=("$v")
done
if (( ${#missing[@]} )); then
  echo "✗ 缺少环境变量: ${missing[*]}" >&2
  echo "  参考 .env.example 填到 .env，或在 CI 里用 Secrets 注入。" >&2
  exit 2
fi

command -v rclone >/dev/null 2>&1 || {
  echo "✗ 未找到 rclone。安装：brew install rclone" >&2
  exit 2
}

# --- 用环境变量配置一个临时 remote，不写 ~/.config/rclone ---
export RCLONE_CONFIG_COS_TYPE=s3
export RCLONE_CONFIG_COS_PROVIDER=TencentCOS
export RCLONE_CONFIG_COS_ACCESS_KEY_ID="$SECRET_ID"
export RCLONE_CONFIG_COS_SECRET_ACCESS_KEY="$SECRET_KEY"
export RCLONE_CONFIG_COS_ENDPOINT="cos.${COS_REGION}.myqcloud.com"
export RCLONE_CONFIG_COS_ACL=public-read

echo "→ 目标：cos:${COS_BUCKET} (${COS_REGION})  源：public/"
rclone sync ./public/ "cos:${COS_BUCKET}/" \
  --checksum \
  --header-upload "Cache-Control: public, max-age=300" \
  --progress $DRY

echo "✓ 完成。若首次部署，记得在 COS 控制台开启「静态网站」并把默认首页设为 index.html、错误文档设为 404.html。"
