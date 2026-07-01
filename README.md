# PSoC SmartShunt CAN 対向テスト (Raspberry Pi)

PSoC のスマートシャント CAN 連携（`0x0B0` / `0x084` / `0x0B1`）を検証する Python ツールです。  
仕様は [`docs/CAN_SPECIFICATION.md`](docs/CAN_SPECIFICATION.md) を参照してください。

## 前提

- Raspberry Pi + CAN HAT（SocketCAN `can0`）
- ボーレート **250 kbps**（PSoC `CAN_1` 設定と一致）
- PSoC と GND 共通、CAN_H / CAN_L 接続

## セットアップ

Raspberry Pi OS (Bookworm 以降) では **システムの `pip` で直接インストールできません**（PEP 668）。シェルスクリプトが venv を自動で使います。

```bash
cd rpi_psoc_shunt_test   # または ~/veDirect など配置したディレクトリ
chmod +x *.sh            # Permission denied が出たら必須（setup.sh でも自動実行）

./setup.sh      # venv 作成 + pip install
./can_up.sh     # can0 を 250 kbps で起動
```

> **Pi のファイルが古い場合**  
> PC 側の `rpi_psoc_shunt_test/` を `~/veDirect` に再コピーしてから `chmod +x *.sh` と `./setup.sh` を実行してください。  
> `ping` / `can_recover.sh` は新しい版に含まれます。

### シェルスクリプト一覧

| スクリプト | 内容 |
|-----------|------|
| `setup.sh` | venv 作成・依存パッケージインストール |
| `can_up.sh` | `can0` を 250 kbps で起動 |
| `can_down.sh` | `can0` を停止 |
| `can_diag.sh` | CAN インタフェース診断 |
| `run.sh` | `psoc_shunt_tester.py` を venv 経由で実行（`activate` 不要） |
| `test_flow.sh` | CAN 起動 → Active 化 → 自動テストを一括実行 |

環境変数（任意）: `CAN_CHANNEL=can0`, `CAN_BITRATE=250000`

手動で venv を使う場合:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### `externally-managed-environment` が出た場合

システム全体の Python に `pip install` しようとすると次のエラーになります。

```
error: externally-managed-environment
```

**対処:** `./setup.sh` を使うか、`python3 -m venv .venv` → `source .venv/bin/activate` のあと venv 内で `pip install` してください。`--break-system-packages` は使わないでください。

## 使い方

`run.sh` 経由なら venv の有効化は不要です。

### 周期通知の監視 (`0x0B0`)

PSoC からの電圧・電流・SOC を表示します。シーケンス番号の欠落も警告します。

```bash
./run.sh listen
```

### オンデマンド要求 (`0x084` → `0x0B1`)

```bash
./run.sh request --req-id voltage
./run.sh request --req-id current
./run.sh request --req-id soc
./run.sh request --req-id basic_set
```

`req-id` には `voltage`, `current`, `soc`, `status`, `energy`, `basic_set` または `0x01` 形式が使えます。

### PSoC Active 化（モータ制御フレーム 1 回送信）

シャントテスト前に PSoC の LCD を「Initializing...」から「Active」へ遷移させる場合、モータ制御 CAN（`0x101`、byte[3]=1 または 2）を 1 回送ります。

```bash
./run.sh activate
./run.sh activate --dev 2
./run.sh activate --can-id 0x080
```

PSoC 側でモータ初期化（`iPhase==2`）が完了していることが前提です。デフォルトで 5 回送信します。

```bash
./run.sh activate
./run.sh activate --dev 2
./run.sh activate --can-id 0x080
./run.sh activate --count 10 --interval 1
```

### CAN 疎通確認（PSoC → Pi）

`activate` の前に PSoC から `0x0B0` が届くか確認してください（周期送信デフォルト 5 秒）。

```bash
./run.sh ping
./run.sh ping --timeout 15
```

### 自動テスト

周期フレーム受信後、主要 `req_id` を順に要求して PASS/FAIL を表示します。

```bash
./run.sh auto --wait-periodic 15 --collect-periodic 6
```

PSoC の周期送信デフォルトは **5 秒** のため、初回 `0x0B0` 待ちは `--wait-periodic 15` 程度を推奨します。

### 一括テスト（CAN 起動〜自動テスト）

```bash
./test_flow.sh
# 待ち時間を変える場合
WAIT_PERIODIC=20 COLLECT_PERIODIC=8 ./test_flow.sh
```

## トラブルシュート

### LCD が「Initializing...」のまま / `activate` で変わらない

`Sent` は **Pi の can0 へ送信できた** だけで、PSoC が受信した証拠ではありません。

1. **CAN 疎通（PSoC → Pi）**
   ```bash
   ./can_up.sh
   ./run.sh ping --timeout 15
   ```
   `FAIL: no 0x0B0` → 配線（CAN_H/L/GND）、250 kbps、`can_up`、PSoC 電源・起動を確認

2. **CAN 送信の目視確認**
   ```bash
   candump can0
   ```
   別ターミナルで `./run.sh activate` → `101` フレームが見えるか

3. **タイミング** — PSoC 起動から数秒後（モータ初期化完了後）に activate
   ```bash
   sleep 5 && ./run.sh activate
   ```

Active 表示の条件（PSoC 側・ファーム変更なし）:
- CAN `0x101` または `0x080` を受信 → `bRaspInit = 1`
- メインループが `iPhase == 2`
- 上記成立時に LCD「Active」へ切替

### `candump can0` で何も表示されない

**バス上にフレームが一切ない状態**です。`activate` の `Sent` 以前に、CAN インタフェース／HAT の問題が多いです。

```bash
sudo apt install can-utils iproute2
./can_diag.sh
```

確認ポイント:

| 確認 | コマンド | 正常な例 |
|------|----------|----------|
| インタフェース存在 | `ip -br link \| grep can` | `can0 UP` |
| 起動状態 | `ip -details link show can0` | `state UP`, `bitrate 250000` |
| 未起動なら | `./can_up.sh` | `state UP` になる |
| 自前送信テスト | `cansend can0 101#0000000100000000` | エラーなし |

**`can0` 自体が無い場合**（`Device does not exist`）:

- CAN HAT 用の **device-tree overlay** が未設定、または **再起動していない**
- `/boot/firmware/config.txt`（Bookworm）または `/boot/config.txt` を確認

MCP2515 HAT の例（ボードにより `interrupt` / `oscillator` は要確認）:

```
dtparam=spi=on
dtoverlay=mcp2515-can0,oscillator=16000000,interrupt=25
```

設定変更後は **必ず reboot**。

**`can0` は UP だが candump が空のまま**:

1. `./can_up.sh` を実行したか
2. 別ターミナルで `./run.sh activate` を同時実行しているか（candump だけでは送信されない）
3. PSoC 電源・起動済みか（`0x0B0` 周期送信は約 5 秒間隔）
4. CAN_H / CAN_L / **GND 共通**、終端抵抗（120Ω）

```bash
# ターミナル1
candump can0

# ターミナル2
./can_up.sh
./run.sh activate
```

PSoC からの受信確認:

```bash
./run.sh ping --timeout 15
```

### `request` が `req_id / req_seq mismatch` になる

`0x0B0`（周期）は受信できるが `0x084` → `0x0B1`（オンデマンド）だけ失敗する場合:

| 受信した `0x0B1` | 意味 |
|-----------------|------|
| `00 00 01 ...`（req=0, UNSUPPORTED） | PSoC が **req_id=0** として処理（`0x084` 要求が届いていない可能性） |
| 応答なし | タイムアウト — `./run.sh request --timeout 2` を試す |

**切り分け（candump）:**

```bash
# ターミナル1
candump -x can0

# ターミナル2（listen は止めてから）
./run.sh request --req-id voltage
```

期待されるバス上の流れ:

```
can0  084   [8]  01 01 00 00 00 00 00 00    ← Pi 送信
can0  0B1   [8]  01 01 00 ...                ← PSoC 応答（先頭 01 01 が req_id/seq）
```

- `084` が見えない → Pi 送信側の問題
- `084` はあるが `0B1` が `00 00 01` → **PSoC 側**が `0x084` を正しく受信していない（書き込みファームとソースの差、CAN RX メールボックス設定など）
- `0B1` が `01 01 00` なのに FAIL → Pi スクリプトを最新版に更新

> 周期 `0x0B0` だけ動く場合、VE.Direct → 内部バッファ → 周期送信は動作、**オンデマンド受信（RX `0x084`）だけ未対応のファーム**の可能性があります。

### `can0` が `BUS-OFF` / `DOWN` / `NO-CARRIER` になる

**`candump` 自体が can0 を DOWN にするわけではありません。**

ログの流れは次のとおりです。

1. `./can_up.sh` 後 → `UP` / `ERROR-PASSIVE`（バスに応答ノードがいないとここになりやすい）
2. `./run.sh activate` で送信 → **他ノードから ACK が返らない**
3. 送信エラーが蓄積 → **`can state BUS-OFF`** → `DOWN` / `NO-CARRIER`

CAN は **最低 2 ノード**（Pi + PSoC）が正しく接続されていないと、送信のたびにエラーになります。

**対処（順番）:**

1. **PSoC の電源 ON・起動完了**（Initializing 画面まで進んでいる）
2. **配線**: CAN_H ↔ CAN_H、CAN_L ↔ CAN_L、**GND 共通**
3. **終端抵抗 120Ω**（バス端または PSoC 側）
4. **ビットレート 250 kbps**（PSoC と一致）
5. **BUS-OFF 復旧**:
   ```bash
   ./can_recover.sh
   # または
   sudo ip link set can0 down && ./can_up.sh
   ```
6. PSoC が応答してから送信:
   ```bash
   ./can_recover.sh
   ./run.sh ping --timeout 15    # 0x0B0 が来ることを確認してから
   ./run.sh activate
   ```

`ip -details link show can0` で確認:

| `can state` | 意味 |
|-------------|------|
| `ERROR-ACTIVE` | 正常に通信できている |
| `ERROR-PASSIVE` | エラーあり（相手未接続など） |
| `BUS-OFF` | 送信失敗が多すぎる → `./can_recover.sh` |

`can_up.sh` は `restart-ms 100` を設定済み（BUS-OFF からの自動復帰用）。

## オプション

| オプション | 説明 |
|-----------|------|
| `--channel can0` | CAN インタフェース名 |
| `--interface socketcan` | python-can バックエンド |
| `--bitrate 250000` | ビットレート（参考値） |

## ファイル構成

| ファイル | 内容 |
|---------|------|
| `setup.sh` | venv 作成・依存インストール |
| `can_up.sh` / `can_down.sh` | SocketCAN 起動・停止 |
| `can_recover.sh` | BUS-OFF から can0 復旧 |
| `can_diag.sh` | CAN HAT / can0 の診断 |
| `run.sh` | CLI ラッパー（venv 自動使用） |
| `test_flow.sh` | 一括テストフロー |
| `shunt_protocol.py` | CAN フレームのエンコード／デコード |
| `psoc_shunt_tester.py` | CLI（listen / request / activate / auto） |
