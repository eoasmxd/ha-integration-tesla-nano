# Tesla Nano for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Home Assistant Version](https://img.shields.io/badge/Home%20Assistant-2024.4.0%2B-blue.svg)](https://www.home-assistant.io/)
[![Release](https://img.shields.io/github/v/release/eoasmxd/ha-integration-tesla-nano)](https://github.com/eoasmxd/ha-integration-tesla-nano/releases)

[English](README.md) | 简体中文

一个简单易用的 Home Assistant 特斯拉只读集成——直连特斯拉官方接口，无需经过任何第三方服务，开箱即用。

---

### 核心特点

- **直连官方服务**：无需第三方中转、开发者账号、公网域名或代理。
- **只读实体**：专注于查看车辆状态。
- **防休眠打扰**：按车况自动调整更新频率，避免频繁唤醒车辆。

### 包含的数据

添加后会自动生成中英文双语实体，覆盖常用车况：

| 分类 | 主要内容 |
| :--- | :--- |
| **电量与充电** | 电量、续航、充电状态、功率、电压、电流、充电上限、充满剩余时间 |
| **空调与环境** | 车内外温度、设定温度、空调开关、除霜、座椅与方向盘加热 |
| **行驶与位置** | 车辆位置、车速、档位、驱动功率、总里程、导航信息 |
| **车身与安全** | 车门锁、四门两箱四窗、哨兵模式、四轮胎压与告警、车机软件版本 |
| **操作** | **车辆在线 / 唤醒**开关 |

### 安装方法

#### 方式一：通过 Marketplace 安装（推荐）

[![在 Marketplace 中打开此仓库](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=eoasmxd&repository=ha-integration-tesla-nano&category=integration)

1. 前往 **设置 -> Marketplace**，点击右上角 **`⋮` -> 自定义存储库**。
2. 添加 `https://github.com/eoasmxd/ha-integration-tesla-nano`，类别选择 **集成（Integration）**。
3. 搜索 **Tesla Nano**，点击 **下载**。

#### 方式二：手动安装

1. 将 `custom_components/tesla_nano` 复制到 Home Assistant 的 `<config>/custom_components/tesla_nano/` 目录。
2. 重启 Home Assistant。

### 添加集成

1. 前往 **设置 -> 设备与服务 -> 添加集成**，搜索 **Tesla Nano**。
2. 选择账号所属区域（**中国大陆** 或 **全球（海外）**）。
3. 在浏览器中打开提示的登录链接并登录。跳转到空白页或“Page Not Found”页面后，复制地址栏中的完整网址粘贴回输入框。
4. 勾选要添加的车辆即可完成。

### 使用说明

- **更新频率**：默认开车或开空调时每 **6 秒**刷新，充电或刚停车过渡期（5 分钟）每 **60 秒**刷新，空闲时每 **10 分钟**静默检查，休眠时每 **60 分钟**唤醒一次。这 4 项间隔均可在集成 **配置** 中独立调整（定时唤醒设为 **0** 可关闭）。
- **登录保持**：登录状态会在后台自动续期。如果账号失效，集成会自动停止请求并提醒你重新登录；平时也可随时通过集成菜单 **`⋮` -> 重新配置** 手动重新登录，不会丢失任何实体或历史记录。

---

## 相关链接

- 项目仓库：[eoasmxd/ha-integration-tesla-nano](https://github.com/eoasmxd/ha-integration-tesla-nano)
- 问题反馈：[GitHub Issues](https://github.com/eoasmxd/ha-integration-tesla-nano/issues)
