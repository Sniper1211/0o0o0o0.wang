#!/usr/bin/env bash
# 上线前检查：备案号占位符没替换就不许发布（假备案号比没有更糟）。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 2

fail=0

if grep -RIn -- 'XXXXXXXX' public/ 2>/dev/null; then
  echo "✗ 备案号还是占位符（见上）。换成真实备案号再发布。" >&2
  fail=1
fi

if grep -RIn -- 'TODO:' public/ 2>/dev/null; then
  echo "! 上面是未处理的 TODO，不阻塞发布，但你确认一下是否要先改。" >&2
fi

if grep -RInE 'src="https?://|href="https?://[^"]*\.(css|js)"' public/*.html 2>/dev/null; then
  echo "! 页面引用了外部资源，境内访问会变慢/失败，确认是有意的。" >&2
fi

exit "$fail"
