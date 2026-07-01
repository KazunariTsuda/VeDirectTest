#!/usr/bin/env bash
# PSoC スマートシャントテスト: venv 作成と依存パッケージインストール
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

# Windows からコピーした場合に実行権限が無いことがある
chmod +x ./*.sh 2>/dev/null || true

if ! python3 -c 'import venv' 2>/dev/null; then
    echo "python3-venv が必要です。インストールします..."
    sudo apt update
    sudo apt install -y python3-venv python3-full
fi

if [[ ! -d .venv ]]; then
    echo "Creating virtual environment: $ROOT/.venv"
    python3 -m venv .venv
fi

echo "Installing Python packages..."
.venv/bin/pip install -U pip
.venv/bin/pip install -r requirements.txt

echo ""
echo "Setup complete."
echo "  CAN 起動:     ./can_up.sh"
echo "  疎通確認:     ./run.sh ping --timeout 15"
echo "  テスト実行:   ./run.sh listen"
echo "  Active 化:    ./run.sh activate"
echo "  BUS-OFF 復旧: ./can_recover.sh"
echo "  自動テスト:   ./run.sh auto --wait-periodic 15 --collect-periodic 6"
