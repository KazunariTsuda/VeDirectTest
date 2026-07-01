# CAN 通信仕様書

本ドキュメントは `CapSense_CSD_P20` プロジェクトにおける現行 CAN 通信仕様を整理したものです。

## 目次

1. [概要](#概要)
2. [物理層](#物理層)
3. [ネットワーク構成](#ネットワーク構成)
4. [CANopen 仕様（モータ制御）](#canopen-仕様モータ制御)
5. [独自プロトコル（PSoC ↔ 上位システム）](#独自プロトコルpsoc--上位システム)
6. [スマートシャント連携（PSoC ↔ 上位システム）](#スマートシャント連携psoc--上位システム)
7. [タイミング・タイムアウト](#タイミングタイムアウト)
8. [実装上の注意点](#実装上の注意点)
9. [関連ソースファイル](#関連ソースファイル)

---

## 概要

本プロジェクトの CAN バスには、用途の異なる **2系統のプロトコル** が共存しています。

| 系統 | 用途 | 実装 |
|------|------|------|
| CANopen（CiA 301 / CiA 402） | オリエンタルモータ BLVD-KRD ドライバ制御 | CANopenNode スタック + 手動 SDO フレーム送信 |
| 独自プロトコル | PSoC ↔ 上位システム間のセンサ・状態・速度指令 | `function.c` / `CAN_1_TX_RX_func.c` |
| 独自プロトコル（スマートシャント） | スマートシャント計測値の PSoC → 上位システム通知・オンデマンド応答 | **計画（未実装）** |

---

## 物理層

| 項目 | 仕様 |
|------|------|
| コントローラ | PSoC 内蔵 `CAN_1` コンポーネント |
| フレーム形式 | 標準 ID（11 bit）、データフレーム |
| ボーレート | **250 kbps** |
| プリスケーラ | `CAN_1_BITRATE = 5`（実効分周 6） |
| タイミングセグメント | TSEG1 = 12、TSEG2 = 1 |

設定箇所:

- ハードウェア: PSoC Creator `CAN_1` コンポーネント（`Generated_Source/PSoC5/CAN_1.h`）
- ソフトウェア: `CANopen/CO_main_basic.c` の `CANopen_Init()`（`bitRate = 250`）

---

## ネットワーク構成

```
┌─────────────┐     独自 CAN ID      ┌─────────────┐     （別インタフェース）  ┌──────────────┐
│  上位       │◄────────────────────►│    PSoC     │◄───────────────────────►│ スマート     │
│  システム   │                      │  Node ID=1  │                         │ シャント     │
│（Raspberry  │                      └──────┬──────┘                         └──────────────┘
│  Pi 等）    │                             │
└─────────────┘               CANopen SDO / NMT / RPDO
                                            │
                         ┌──────────────────┴──────────────────┐
                         ▼                                      ▼
                  ┌─────────────┐                        ┌─────────────┐
                  │ BLVD-KRD    │                        │ BLVD-KRD    │
                  │ Node ID = 1 │                        │ Node ID = 2 │
                  │（右モータ）  │                        │（左モータ）  │
                  └─────────────┘                        └─────────────┘
```

| ノード | 役割 | Node ID |
|--------|------|---------|
| PSoC | CANopen マスタ相当（NMT 送信、SDO クライアント、RPDO 受信）。スマートシャント計測値の集約・CAN 配信 | **1** |
| 右モータ（BLVD-KRD） | CiA 402 スレーブ | **1** |
| 左モータ（BLVD-KRD） | CiA 402 スレーブ | **2** |
| 上位システム（Raspberry Pi 等） | 独自プロトコルで PSoC と通信 | CANopen 外 |
| スマートシャント | バッテリー電圧・電流・SOC 等を PSoC へ提供 | CAN バス外（PSoC 直結） |

オブジェクトディクショナリはオリエンタルモータ **BLVD-KRD** の EDS を使用しています。

- 右モータ用: `CANopen/application/OD.h`（`BLVD-KRD-R.xdd`）
- 左モータ用: `CANopen/application/OD_2nd.h`（`BLVD-KRD-Left.xdd`）

---

## CANopen 仕様（モータ制御）

### 制御方式（現状）

| 方式 | 関数 | 状態 |
|------|------|------|
| SDO 直書き（運用中） | `sendMotorSpeed3nd()` | Index `0x60FF`（Target Velocity）へ Expedited Write |
| RPDO 送信 | `sendMotorSpeed()` | 実装あり（`0x201`）、メインループでは未使用 |
| TPDO 送信 | `sendVelocityPDO()` | **未実装**（空関数） |

速度指令は **約 50 ms 周期**で左右モータを交互に送信します（`main.c` case 2）。

### モータ初期化シーケンス

起動時（`main.c` の `iPhase == 1`）に、Node 1・Node 2 それぞれに以下を実行します。

| 順序 | 関数 | CAN ID | 内容 |
|------|------|--------|------|
| 1 | `sendMotorSetup(node, 0)` | `0x000` | NMT: Enter Pre-Operational（`0x80`） |
| 2 | `sendMotorSetup(node, 1)` | `0x000` | NMT: Start Remote Node（`0x01`） |
| 3 | `sendMotorContol(node, 1)` | `0x60x` | Controlword `0x0006`（Shutdown） |
| 4 | `sendMotorContol(node, 2)` | `0x60x` | Controlword `0x0007`（Switch On） |
| 5 | `sendMotorContol(node, 3)` | `0x60x` | Controlword `0x000F`（Enable Operation） |
| 6 | `sendMotorMode(node, 1)` | `0x60x` | Modes of Operation `0x03`（Profile Velocity） |
| 7 | `setMaxMotorSpeed(node, 6000)` | `0x60x` | Index `0x6080` = 6000 rpm |
| 8 | `setProfileVelocity(node, 6000)` | `0x60x` | Index `0x6081` = 6000 rpm |
| 9 | `setAccelerationRamp(node, 4000)` | `0x60x` | Index `0x6083` = 4000 ms |
| 10 | `setDecelerationRamp(node, 4000)` | `0x60x` | Index `0x6084` = 4000 ms |
| 11 | `setTorqueLimit(node, 1000)` | `0x60x` | Index `0x6072` = 1000（‰） |

### SDO 通信 ID

| 方向 | Node 1 | Node 2 |
|------|--------|--------|
| クライアント → サーバ（要求） | `0x601` | `0x602` |
| サーバ → クライアント（応答） | `0x581` | `0x582` |

### 速度指令フォーマット（`sendMotorSpeed3nd`）

| 項目 | 値 |
|------|-----|
| CAN ID | `0x600 + NodeID` |
| SDO コマンド | `0x23`（4 バイト書込） |
| Index | `0x60FF`（Target Velocity） |
| SubIndex | `0x00` |
| データ | 32 bit signed、リトルエンディアン、単位 rpm |

例: 1000 rpm → `E8 03 00 00`

### Controlword 一覧（CiA 402）

| 動作 | 値 | 用途 |
|------|-----|------|
| Shutdown | `0x0006` | Ready to Switch On |
| Switch On | `0x0007` | Switched On |
| Enable Operation | `0x000F` | 運転可能状態 |
| Disable Voltage | `0x0000` | 電圧遮断 |
| Quick Stop | `0x0002` | 急停止 |
| Fault Reset | `0x0080` | エラーリセット |

### RPDO 受信設定（`CO_application.c`）

起動時 `app_programStart()` で設定されます。

| モータ | RPDO COB-ID | マッピング |
|--------|-------------|-----------|
| 右（Node 1） | `0x38A` | `0x6041` Statusword（16 bit）+ `0x6064` Position Actual（32 bit） |
| 左（Node 2） | `0x38B` | 同上 |

### SYNC 設定

| 項目 | 値 |
|------|-----|
| SYNC COB-ID | `0x080` |
| 通信周期（`0x1006`） | 100 ms（100000 µs） |

### 障害復帰

`recoverFromFault(nodeId)` により Controlword を順次送信します。

```
0x80（Fault Reset）→ 0x06（Shutdown）→ 0x07（Switch On）→ 0x0F（Enable Operation）
```

`readErrorCode(nodeId)` により Index `0x603F`（Error Code）の SDO 読出し要求も可能です。

---

## 独自プロトコル（PSoC ↔ 上位システム）

`function.c` の `send_Raspberry()` および `CAN_1_TX_RX_func.c` の受信 ISR で処理されます。  
上位システムは Raspberry Pi を想定していますが、同一 CAN プロトコルに従う他機器も対象とします。

### PSoC → 上位システム（送信）

1 秒周期で `iCycSeq` によりローテーション送信します（`main.c`）。

| CAN ID | DLC | 関数 | データ内容 |
|--------|-----|------|-----------|
| `0x0A0` | 4 | `send_switch()` | `[Pwr, Remote, Safety, Ems]` |
| `0x090` | 8 | `send_amptemp()` | `amp, tmp1, tmp2, tmp3`（各 uint16、ビッグエンディアン） |
| `0x0C0` | 4 | `send_Corr()` | `[Corr_left, Corr_right, -, -]` |

#### `0x090` データレイアウト

| Byte | 内容 |
|------|------|
| 0-1 | 電流値（amp）上位・下位 |
| 2-3 | 温度1（tmp1） |
| 4-5 | 温度2（tmp2） |
| 6-7 | 温度3（tmp3） |

#### レガシー定義（現行周期送信では未使用）

`main.c` に以下の ID 定義がありますが、現在の周期送信では使用していません。

| CAN ID | 用途 |
|--------|------|
| `0x010` | ALARM |
| `0x011` | KEY |
| `0x021` | RPM |
| `0x031` | TRG |
| `0x101` | LED |

### 上位システム → PSoC（受信）

PSoC Creator の RX メールボックス設定（`Generated_Source/PSoC5/CAN_1.c`）より。

| メールボックス | CAN ID | ハンドラ | 用途 | 状態 |
|---------------|--------|----------|------|------|
| RX0 | `0x101` | `CAN_1_ReceiveMsgMotor_Cmd` | モータ制御指令 | 有効 |
| RX1 | `0x102` | `CAN_1_ReceiveMsg1` | 予約 | 処理なし |
| RX2 | `0x080` | `CAN_1_ReceiveMsg2` | モータ制御指令（RX0 と同処理） | 有効 |
| RX3 | `0x081` | `CAN_1_ReceiveMsgMotor1_Alarm` | モータ1 アラーム | 有効 |
| RX4 | `0x082` | `CAN_1_ReceiveMsgMotor2_Alarm` | モータ2 アラーム | 有効 |
| RX5 | `0x083` | `CAN_1_ReceiveMsgSet_Raram` | 設定パラメータ | 有効 |
| RX6 | （未設定） | `CAN_1_ReceiveMsg6` | 赤レーザー制御 | コードのみ |

### モータ制御フレーム（`0x101` / `0x080`）

DLC: 8 バイト

| Byte | フィールド | 型 | 説明 |
|------|-----------|-----|------|
| 0 | `sp` | uint8 | 速度パラメータ |
| 1 | `dst` | uint8 | 目的地 |
| 2 | `bAct` | uint8 | 動作指令（**9 = ソフトウェアリセット**） |
| 3 | `bDev` | uint8 | デバイス選択（下表参照） |
| 4-5 | `acc` | int16 | 加速度（byte[4] + byte[5] << 8） |
| 6-7 | `speed` | int16 | 速度（byte[6] + byte[7] << 8） |

#### `bDev`（byte[3]）の値

| 値 | 動作 |
|----|------|
| 0 | 無視 |
| 1 | モータ1 のみ更新、`bRaspInit = 1`、`iCyncTmr` リセット |
| 2 | モータ2 のみ更新、同上 |
| 3 | 両モータ同一速度で更新 |
| 4 | 差動制御（**コメントアウト済み・未使用**） |

受信データは `MotorCtl1` / `MotorCtl2`（`common.h` の `strMCntl`）に格納されます。

```c
struct strMCntl {
    char  bDev;    /* デバイス選択 */
    char  bAct;    /* 動作指令 */
    char  dst;     /* 目的地 */
    char  sp;      /* 速度パラメータ */
    int   speed;   /* 速度指令 */
    int   acc;     /* 加速度 */
};
```

### 設定パラメータフレーム（`0x083`）

| byte[0] | 意味 |
|---------|------|
| 0 | 無視 |
| 1 | 温度設定: `byte[1] × 10` を `SetParamPSoc` に格納 |
| 2 以降 | 未使用 |

### アラーム受信フレーム（`0x081` / `0x082`）

| Byte | 内容 |
|------|------|
| 2-3 | 16 bit アラームコード → `MotorAlarm1` / `MotorAlarm2` |

### CondInfo（状態情報）— 無効化済み

`strCondInfo`（RTK / WiFi / バッテリー / ジョイスティック / オンライン状態）の受信処理は、旧 RX4 ハンドラにあったが現在はコメントアウトされています。

---

## スマートシャント連携（PSoC ↔ 上位システム）

> **ステータス: 計画仕様（未実装）**  
> 本章はスマートシャントから取得したパラメータを、上位システムと CAN でやり取りするための追加仕様です。

### 概要

PSoC はスマートシャント（CAN バス外の別インタフェース）からバッテリー関連パラメータを取得し、上位システムへ CAN で配信します。

| 通信種別 | 方向 | 概要 |
|----------|------|------|
| 周期通知 | PSoC → 上位システム | バッテリー電圧・電流・SOC を **常時・一定周期** で送信し続ける |
| オンデマンド応答 | 上位システム → PSoC → 上位システム | 上位システムからのリクエストを受信し、要求されたパラメータを返す |

周期通知とオンデマンド応答は独立して動作します。リクエストがなくても周期通知は停止しません。

### データソース（PSoC 内部）

PSoC はスマートシャントから取得した最新値を内部バッファに保持します。CAN 送信時はこのバッファを参照します。

```c
/* 計画: common.h 等に追加予定 */
struct strSmartShuntData {
    uint16_t voltage_mV;    /* バッテリー電圧 [mV]       */
    int16_t  current_mA;    /* バッテリー電流 [mA]（充電=正、放電=負） */
    uint8_t  soc_percent;   /* SOC [0〜100 %]            */
    uint8_t  status;        /* ステータスフラグ           */
    uint32_t energy_Wh;     /* 累積エネルギー [Wh]（任意）  */
    /* 以下、オンデマンド応答用の拡張パラメータ */
};
```

スマートシャントとの物理インタフェースは **VE.Direct（UART 19200 bps）** です（`VEDirect` コンポーネント / `VeDirectApp`）。  
本章では **PSoC ↔ 上位システム間の CAN 仕様** のみを定義します。

#### スマートシャントで取得可能なパラメータ（参考）

VE.Direct 経由で SmartShunt からは電圧（`V`）・電流（`I`）・SOC 以外にも、履歴データ **H1〜H18**（最深放電量、充電サイクル回数、累積エネルギー等）が毎秒送信されます。

- **CAN 連携の対象**は本章のとおり **電圧・電流・SOC**（周期通知）およびオンデマンド `req_id` で定義した項目のみです。
- **H1〜H18 の意味・単位**は CAN 仕様の対象外です。参考として [`VEDirect_Setup.md`](../VEDirect_Setup.md) 第7章および [`VeDirectApp.h`](../CapSense_CSD_P20.cydsn/VeDirectApp.h) を参照してください。
- 公式定義の正本: [VE.Direct-Protocol-3.34.pdf](https://www.victronenergy.com/upload/documents/VE.Direct-Protocol-3.34.pdf)

### CAN ID 割当（計画）

| CAN ID | 方向 | 用途 | RX メールボックス（予定） |
|--------|------|------|--------------------------|
| `0x0B0` | PSoC → 上位 | バッテリー周期通知（電圧・電流・SOC） | — |
| `0x0B1` | PSoC → 上位 | パラメータ応答（オンデマンド） | — |
| `0x084` | 上位 → PSoC | パラメータリクエスト | RX1（`0x102` の代替候補）または新規 RX |

> CAN ID は既存メッセージ（`0x090` 電流・温度、`0x0A0` スイッチ等）と重複しないよう割り当てています。実装前にバス上の全ノードで最終確認してください。

### 周期通知（PSoC → 上位システム）

バッテリー電圧・電流・SOC を **常時・一定周期** で送信します。

| 項目 | 仕様 |
|------|------|
| CAN ID | `0x0B0` |
| DLC | 8 |
| 送信周期 | **100 ms**（推奨初期値。変更可） |
| 送信条件 | PSoC 起動後、スマートシャント初期化完了以降は常時送信 |

#### `0x0B0` データレイアウト

各フィールドは **ビッグエンディアン**（既存 `0x090` と同様）とします。

| Byte | フィールド | 型 | 単位・範囲 | 説明 |
|------|-----------|-----|-----------|------|
| 0-1 | `voltage` | uint16 | mV | バッテリー電圧 |
| 2-3 | `current` | int16 | mA | バッテリー電流（充電 = 正、放電 = 負） |
| 4 | `soc` | uint8 | 0〜100 | State of Charge [%] |
| 5 | `status` | uint8 | ビットフラグ | 下表参照 |
| 6-7 | `seq` | uint16 | — | シーケンスカウンタ（欠落検出用） |

#### `status`（byte[5]）ビット定義

| Bit | 名称 | 説明 |
|-----|------|------|
| 0 | `VALID` | 1 = スマートシャントデータ有効 |
| 1 | `COMM_ERR` | 1 = スマートシャント通信異常 |
| 2 | `OVER_VOLT` | 1 = 過電圧 |
| 3 | `UNDER_VOLT` | 1 = 低電圧 |
| 4 | `OVER_CURRENT` | 1 = 過電流 |
| 5〜7 | — | 予約（0 固定） |

通信異常時（`COMM_ERR = 1`）も周期送信は継続し、最後に取得できた値またはゼロを送信します。

### オンデマンド要求・応答

上位システムが任意のタイミングでパラメータの読出しを要求できます。PSoC は受信したリクエストに対し、該当パラメータを応答フレームで返します。

#### リクエスト（上位システム → PSoC）

| 項目 | 仕様 |
|------|------|
| CAN ID | `0x084` |
| DLC | 2〜8 |

| Byte | フィールド | 説明 |
|------|-----------|------|
| 0 | `req_id` | 要求 ID（下表） |
| 1 | `req_seq` | リクエスト識別子（応答と照合） |
| 2-7 | — | 予約（0x00 固定） |

#### `req_id` 一覧

| 値 | パラメータ | 応答データ |
|----|----------|-----------|
| `0x01` | バッテリー電圧 | `voltage_mV`（uint32, mV） |
| `0x02` | バッテリー電流 | `current_mA`（int32, mA） |
| `0x03` | SOC | `soc_percent`（uint8, %） |
| `0x04` | ステータス | `status`（uint8, ビットフラグ） |
| `0x05` | 累積エネルギー | `energy_Wh`（uint32, Wh） |
| `0x10` | 基本3点セット | 電圧・電流・SOC を 1 フレームで返送（`0x0B0` と同レイアウト） |
| `0xFF` | 全パラメータ | 複数フレームまたは拡張応答（将来拡張） |

未対応の `req_id` を受信した場合は、`status` の `COMM_ERR` 相当を立てた応答、または応答なし（実装方針として選択）とします。

#### 応答（PSoC → 上位システム）

| 項目 | 仕様 |
|------|------|
| CAN ID | `0x0B1` |
| DLC | 8 |
| 応答期限 | リクエスト受信後 **50 ms 以内**（推奨） |

| Byte | フィールド | 説明 |
|------|-----------|------|
| 0 | `req_id` | リクエストの `req_id` をエコーバック |
| 1 | `req_seq` | リクエストの `req_seq` をエコーバック |
| 2 | `result` | `0x00` = 正常、`0x01` = 未対応 ID、`0x02` = データ無効 |
| 3-6 | `data` | パラメータ値（リトルエンディアン、4 バイト） |
| 7 | `data_len` | 有効データ長（1〜4 バイト） |

`req_id = 0x10`（基本3点セット）の場合は `data` フィールドではなく、byte[3] 以降に `0x0B0` と同一レイアウトで格納します（DLC = 8）。

### 通信シーケンス

#### 周期通知（常時）

```
PSoC                          上位システム
  |                                |
  |------ 0x0B0 [V,I,SOC] -------->|  100 ms 毎
  |------ 0x0B0 [V,I,SOC] -------->|
  |------ 0x0B0 [V,I,SOC] -------->|
  |              ...               |
```

#### オンデマンド要求

```
上位システム                     PSoC
  |                                |
  |------ 0x084 [req_id, seq] ---->|
  |<----- 0x0B1 [req_id, seq, data]|  50 ms 以内
  |                                |
```

周期通知はリクエスト処理中も継続します。

### 実装予定箇所

| 処理 | 予定ファイル |
|------|-------------|
| 周期送信 `send_battery_status()` | `function.c` |
| リクエスト受信 ISR | `CAN_1_TX_RX_func.c`（RX メールボックス追加） |
| 応答送信 `send_shunt_response()` | `function.c` |
| スマートシャント読出し・バッファ更新 | `main.c` または専用ドライバ |
| データ構造体定義 | `common.h` |

---

## タイミング・タイムアウト

| 項目 | 値 | 根拠 |
|------|-----|------|
| システムタイマ周期 | 1 ms | `Timer_1`（period = 999）+ `isr_1` |
| モータ速度送信周期 | 約 50 ms | `iTimerMot > 50` |
| 上位システムへの周期通知 | 約 1 秒 | `iRaspTmr >= 1000` |
| **バッテリー周期通知（計画）** | **100 ms** | `0x0B0` スマートシャント連携 |
| **パラメータ応答期限（計画）** | **50 ms 以内** | `0x084` リクエスト受信後 |
| モータ指令タイムアウト | 1 秒 | `iCyncTmr >= 1000` で速度 0 を送信 |
| CANopen スタック周期 | 1 ms | `CySysTickSetCallback(0, CO_process)` |
| SYNC 周期 | 100 ms | OD `0x1006` = 100000 µs |

### モータ指令タイムアウトの動作

1. RPi からモータ指令（`0x101` / `0x080`）を受信すると `iCyncTmr` がリセットされる
2. `iCyncTmr < 1000` かつ `bRaspInit == 1` の間は `MotorCtl1/2.speed` をモータへ送信
3. 1 秒間指令がない場合は速度 **0** を送信し、モータを停止

---

## 実装上の注意点

### 二重プロトコルの共存

CANopen スタック（CANopenNode）と独自フレーム送信（`CAN_1_SendMsg` / `CO_CANsend`）が同一バス上で併用されています。ID の衝突に注意してください。

### 速度制御は SDO 直叩き

OD 上の TPDO1 には `0x6040`（Controlword）+ `0x60FF`（Target Velocity）のマッピングが定義されていますが、実際の速度更新は `CO_CANsend` による手動 SDO フレーム送信です。CANopen スタックの SDO クライアント状態機械は経由しません。

### 未実装・レガシー

| 項目 | 状態 |
|------|------|
| スマートシャント CAN 連携（`0x0B0` / `0x0B1` / `0x084`） | **計画仕様のみ** |
| `sendVelocityPDO()` | 空関数 |
| `CondInfo` 受信（RTK 等） | 無効化 |
| `bDev == 4` 差動速度制御 | コメントアウト |
| `sendMotorSpeed()`（RPDO 方式） | 実装あり、未使用 |

### スタック周期処理

`CO_process` は SysTick コールバックとして 1 ms 周期で呼ばれますが、`CO_process_RPDO()` / `CO_process_TPDO()` は別途呼ばれていません。モータ位置フィードバックの RPDO 処理がスタック経由で正しく動作しているかは、実機確認が必要です。

---

## 関連ソースファイル

| ファイル | 内容 |
|----------|------|
| `CapSense_CSD_P20.cydsn/main.c` | メインループ、モータ初期化・速度制御 |
| `CapSense_CSD_P20.cydsn/function.c` | RPi 向け独自 CAN 送信 |
| `CapSense_CSD_P20.cydsn/common.h` | 通信データ構造体定義 |
| `CapSense_CSD_P20.cydsn/CANopen/CO_main_basic.c` | CANopen 初期化、NMT/SDO モータ制御関数 |
| `CapSense_CSD_P20.cydsn/CANopen/CO_application.c` | RPDO/SYNC 設定、位置受信コールバック |
| `CapSense_CSD_P20.cydsn/CANopen/application/OD.h` | 右モータ OD 定義（BLVD-KRD） |
| `CapSense_CSD_P20.cydsn/CANopen/application/OD_2nd.h` | 左モータ OD 定義 |
| `CapSense_CSD_P20.cydsn/Generated_Source/PSoC5/CAN_1.c` | RX メールボックス ID 設定 |
| `CapSense_CSD_P20.cydsn/Generated_Source/PSoC5/CAN_1_TX_RX_func.c` | 受信 ISR・フレーム解析 |
| `docs/CAN_SPECIFICATION.md` 第6章（計画） | スマートシャント CAN 連携仕様 |
| `VEDirect_Setup.md` 第7章（参考） | VE.Direct 履歴データ H1〜H18 の意味・単位 |
| `CapSense_CSD_P20.cydsn/VeDirectApp.h` | スマートシャント全パラメータの型定義 |

---

*最終更新: コードベース `CapSense_CSD_P20` 現状 + スマートシャント連携計画仕様（2026年7月）*
