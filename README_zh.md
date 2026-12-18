<div align="center">

<h1>Unitree 四足工业巡检任务引擎（<code>v2.1.0</code>）</h1>

<p><strong>面向宇树 B2 / B2-Ex / As2-W / Go2-W 的实时油田/变电站数字孪生巡检状态机仿真器、浏览器交互控制台、ROS 2 Nav2 <code>FollowWaypoints</code> YAML 导出器、3D 电子围栏与红外/气体审计报告工具。</strong></p>

<p>
  <a href="README.md">🌎 English</a> |
  <span>🇨🇳 <strong>简体中文</strong></span>
</p>

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-2563EB?style=flat-square" alt="Apache 2.0 协议"></a>
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Unitree-B2--Ex%20%7C%20B2%20%7C%20As2--W%20%7C%20Go2--W-0F172A?style=flat-square" alt="宇树四足">
  <img src="https://img.shields.io/badge/ROS_2-Nav2_FollowWaypoints-16A34A?style=flat-square" alt="ROS 2 Nav2">
  <a href="https://github.com/guma-robots/guma-unitree-devkit"><img src="https://img.shields.io/badge/Toolkit-guma--unitree--devkit-7C3AED?style=flat-square" alt="GUMA Unitree Toolkit"></a>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/studio-demo/">
        <img src="https://cdn.lllrobots.com/assets/gifs/studio_ops/op_rs_01_9layer_semantic_map.webp" width="100%" alt="9 层语义巡检地图与虚拟安全围栏">
      </a><br>
      <strong>9 层语义巡检地图与安全围栏</strong><br>
      <sub>CAD 配准巡检走廊与虚拟防爆围栏（点击打开 <a href="https://www.lllrobots.com/studio-demo/">3D Studio 沙箱</a>）</sub>
    </td>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/deck/inspection.html">
        <img src="https://cdn.lllrobots.com/assets/gifs/studio_ops/op_rs_03_task_timeline_dispatch.webp" width="100%" alt="拖拽式航点巡检与多机任务流编排">
      </a><br>
      <strong>航点巡检流与 Nav2 禁行区编排</strong><br>
      <sub>火炬禁行、降速警戒与原路安全返航（查看 <a href="https://www.lllrobots.com/deck/inspection.html">工业巡检一页纸方案</a>）</sub>
    </td>
  </tr>
</table>

<p>
  <strong>三大工业场景 1080P 工程实拍与 1:1 保密数字孪生渲染演示（纯英文技术标注 · MP4）：</strong><br>
  <a href="https://www.lllrobots.com/assets/github-media/vid_quadruped_industrial_inspection_en_1080p.mp4">油气田防爆巡检实拍（34.5 秒）</a> ·
  <a href="https://www.lllrobots.com/assets/github-media/vid_quadruped_logistics_render_en_1080p.mp4">重载园区四足物流 1:1 保密渲染（34.0 秒）</a> ·
  <a href="https://www.lllrobots.com/assets/github-media/vid_power_grid_inspection_render_en_1080p.mp4">500 kV 电网变电站 1:1 保密渲染（34.0 秒）</a><br>
  <sub>覆盖宇树 As2-W / B2 / B2-Ex 巡检与重载物流、二开型号边界（<code>As2 X/EDU</code> vs. <code>AIR/PRO</code>）及 <a href="https://github.com/guma-robots/guma-robots-studio"><code>Robots Studio</code></a> <code>L0–L6</code> 三维语义地图与 5 类虚拟安全围栏。</sub>
</p>

</div>

> **⚡ 1 行命令 30 秒跑通（零第三方依赖）**：`pip install --no-deps git+https://github.com/guma-robots/unitree-quadruped-inspection-mission.git@v2.1.0 && inspection-mission serve --preset oilfield --port 8890`  
> **⭐ 点击右上角 Star 收藏**追踪 2026 宇树 B2-Ex / As2-W Nav2 更新 · **💬 [工业巡检工程问答](https://github.com/guma-robots/unitree-quadruped-inspection-mission/discussions)** · **📦 [B2 / B2-Ex / As2-W 整机与方案报价](https://www.lllrobots.com/contact.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission)** · **🔍 [48 项二手验机指南](https://robotandpet.com/guides/48-point-video-inspection.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission)**


<!-- R51_ENTERPRISE_DEV_DELIVERY:START -->
> ### Enterprise Delivery: Quadruped Substation, Perimeter & Security Patrol
> Custom ROS 2 `Nav2` patrol mission deployment, thermal/visible inspection triggers, and 3D geofencing for `B2`, `B2-W`, `Go2`, and `Go2-W`. Standard `IP67` units are non-ATEX/non-Ex; explosive Zone 1/2 areas require certified `B2-Ex` (`custom_quote_only`).
> - **Engineering & Showroom Links**: [Industrial & Security Patrol (EN)](https://www.lllrobots.com/en/solutions/industrial-inspection.html?utm_source=github&utm_medium=dev_card_r51&utm_campaign=unitree-quadruped-inspection-mission) · [Substation Case Architecture (ZH)](https://www.lllrobots.com/solutions/power-grid-substation-inspection.html?utm_source=github&utm_medium=dev_card_r51&utm_campaign=unitree-quadruped-inspection-mission) · [Book Shanghai Showroom Live Demo](https://www.lllrobots.com/en/shanghai-showroom.html?utm_source=github&utm_medium=dev_card_r51&utm_campaign=unitree-quadruped-inspection-mission) · [EU CE / DDP Import Guide (JiFuBao)](https://robotandpet.com/en/guides/eu-ce-vat-ddp-robot-import.html?utm_source=github&utm_medium=dev_card_r51&utm_campaign=unitree-quadruped-inspection-mission)
> - **Direct Engineering Contact**: Hotline `400-160-6010` · Email `hi@lllrobots.com` · WhatsApp `+86 199 0379 9558` · Pre-Owned 48-Pt Desk `hello@info.robotandpet.com` (`400-110-1606`)
>
> ### 企业级开发交付：机器狗变电站巡检、园区安防与自动回充系统开发
> 承接变电站自主巡检、能源管廊与园区安防巡逻定制开发及自动回充调度。安全边界：标准 `B2 / B2-W / Go2-W` 仅具备 `IP67` 防尘防水而非防爆认证；危化 Zone 1/2 区域须选用专项认证 `B2-Ex`（按现场工况书面报价）。
> - **开发对接与上海展厅入口**: [电网与变电站四足巡检方案 (ZH)](https://www.lllrobots.com/solutions/power-grid-substation-inspection.html?utm_source=github&utm_medium=dev_card_r51_zh&utm_campaign=unitree-quadruped-inspection-mission) · [工业巡检方案总览 (EN)](https://www.lllrobots.com/en/solutions/industrial-inspection.html?utm_source=github&utm_medium=dev_card_r51_zh&utm_campaign=unitree-quadruped-inspection-mission) · [预约上海真机展厅巡检实地演示](https://www.lllrobots.com/shanghai-showroom.html?utm_source=github&utm_medium=dev_card_r51_zh&utm_campaign=unitree-quadruped-inspection-mission) · [获取开发定制报价](https://www.lllrobots.com/contact.html?utm_source=github&utm_medium=dev_card_r51_zh&utm_campaign=unitree-quadruped-inspection-mission)
> - **官方商务与技术支持**：上海鼓马机器人 `400-160-6010` / `hi@lllrobots.com` · WhatsApp `+86 199 0379 9558` · 机复宝二手验机 `400-110-1606`
<!-- R51_ENTERPRISE_DEV_DELIVERY:END -->
## ⚡ 3 秒极速运行（数字孪生巡检控制台 + Nav2 航点导出）

纯 Python `3.10+` 标准库零重依赖（`dependencies = []`，无需 PyYAML 或 Node 编译）：

```bash
pip install --no-deps git+https://github.com/guma-robots/unitree-quadruped-inspection-mission.git@v2.1.0
inspection-mission serve --preset oilfield --port 8890
```

浏览器打开 **`http://127.0.0.1:8890`** 即可进入 **油田（`B2-Ex`）/ 220 kV 变电站（`As2-W`）数字孪生控制台**：
- 实时 2D 场站地图：红色禁行围栏、琥珀色限速区、机器狗位姿与轨迹、逐点任务状态徽章。
- **低电量自动返航（`RTH_LOW_BATTERY`）**：沿已验证安全走廊原路退回充电桩，绝不穿越中心禁行围栏。
- **温升（`>= 85 °C`）与四合一气体（`H2S / CH4 / CO / O2`）超限自动暂停（`ALARM_PAUSED`）**，需人工确认告警后方可恢复或返航。
- **单点重试 / 跳过（Retry / Skip）**：当直连捷径会触碰禁行围栏时自动保留安全拐角过境而不停留检测。
- **无阻碍空格急停（`Space`）**：独立急停预留通道（普通连接池满载仍可即时触达）、严格 `estop_event_id` 人工勾选复位。
- 一键导出 **ROS 2 Nav2 `FollowWaypoints` YAML**、**JSON / Markdown 审计报告** 与 **JSONL 遥测日志**。

```bash
# 命令行一键导出通过预检的 ROS 2 Nav2 FollowWaypoints YAML
inspection-mission export-nav2 --preset oilfield --frame-id map --out oilfield_waypoints.yaml
inspection-mission export-nav2 --preset substation --frame-id map --out substation_waypoints.yaml

# 完整离线校验、遥测回放与单元测试
inspection-mission validate-mission examples/oilfield_b2_ex_mission.json
inspection-mission validate-report examples/substation_as2w_report.json
python3 -IB -m unittest discover -s tests -v
```

## 🏭 三大工业场景可运行任务模板（JSON / YAML 零依赖直跑）

所有模板均内置纯 Python 严格解析与校验（无需 PyYAML），直接支持 `validate-mission`、`export-nav2` 与 `serve --mission`：

| 工业场景 | 任务模板路径 | 推荐平台 | 场站等级 | 核心工程覆盖 | 1080P 演示与方案文档 |
| --- | --- | --- | --- | --- | --- |
| **油气田防爆巡检（YAML + JSON）** | [`missions/oilfield_valve_station_b2ex.yaml`](missions/oilfield_valve_station_b2ex.yaml) · [`examples/oilfield_b2_ex_mission.json`](examples/oilfield_b2_ex_mission.json) | `B2-Ex` | `oilfield_zone1_explosive` | 火炬分液罐禁行围栏、含硫管汇限速区、红外测温 + 四合一气体、防爆机型资格门控 | [1080P 实拍](https://www.lllrobots.com/assets/github-media/vid_quadruped_industrial_inspection_en_1080p.mp4) · [巡检一页纸方案](https://www.lllrobots.com/deck/inspection.html) |
| **重载厂区四足物流** | [`missions/quadruped_logistics_campus.yaml`](missions/quadruped_logistics_campus.yaml) | `B2`（`32 kg`） | `general_industrial` | 叉车主通道/行车禁行围栏、雨雪坡道限速、门禁/电梯厅联动、`0.20 m` 门槛爬越 | [1080P 保密渲染](https://www.lllrobots.com/assets/github-media/vid_quadruped_logistics_render_en_1080p.mp4) · [机器狗物流方案](https://www.lllrobots.com/solutions/quadruped-logistics.html) |
| **500 kV 电网变电站** | [`missions/power_grid_substation_500kv.yaml`](missions/power_grid_substation_500kv.yaml) | `B2`（`14.5 kg`） | `substation_hv` | 500 kV 主变/GIS 母线禁行围栏、套管红外测温、SF6 断路器表计、电缆隧道局放与气体检查 | [1080P 保密渲染](https://www.lllrobots.com/assets/github-media/vid_power_grid_inspection_render_en_1080p.mp4) · [电网巡检方案](https://www.lllrobots.com/solutions/power-grid-inspection.html) |

```bash
# 直接校验可运行 YAML 工程任务模板（零第三方依赖）
inspection-mission validate-mission missions/oilfield_valve_station_b2ex.yaml
inspection-mission validate-mission missions/quadruped_logistics_campus.yaml
inspection-mission validate-mission missions/power_grid_substation_500kv.yaml

# 导出 ROS 2 Nav2 FollowWaypoints 与 3D 电子围栏
inspection-mission export-nav2 --mission missions/oilfield_valve_station_b2ex.yaml --out oilfield_b2ex_nav2.yaml --keepout-out oilfield_b2ex_keepout.yaml
inspection-mission export-nav2 --mission missions/quadruped_logistics_campus.yaml --out logistics_nav2.yaml --keepout-out logistics_keepout.yaml
inspection-mission export-nav2 --mission missions/power_grid_substation_500kv.yaml --out grid_500kv_nav2.yaml --keepout-out grid_500kv_keepout.yaml

# 启动本地数字孪生浏览器控制台
inspection-mission serve --mission missions/oilfield_valve_station_b2ex.yaml --port 8890
```

> **客户现场保密（NDA）说明**：因能源、电网及制造客户场站涉密协议要求，本仓库不公开真实涉密客户场站坐标与在运生产工位；仓库内视觉演示与任务模板均基于 1:1 数字孪生渲染演示、脱敏合成坐标系及非涉密实机测试画面构建。

## 🔐 本地安全与现场安全说明

- `inspection-mission serve` 严格仅绑定 IPv4 回环地址（`127.0.0.1`，`localhost` 自动规范化为 `127.0.0.1`；远程查看请走 `ssh -L 8890:127.0.0.1:8890` 或 TLS 反向代理）。配置 `--auth-token` 时，页面壳（`/`）与轻量状态探针（`/api/v1/health`）保持可访问用于 UI 引导，其余状态/导出/SSE/控制接口均强制校验 **`Authorization: Bearer` 请求头鉴权**。
- 仿真器仅在本地运行，不下发任何真机电机指令；真机进入防爆或高压现场前须独立核验防爆资质、原厂手册与独立硬件急停。

## 开源协议与维护方

基于 **Apache License 2.0** 开源（[`LICENSE`](LICENSE)、[`NOTICE`](NOTICE)），由 [上海鼓马机器人有限公司（GUMA Robots）](https://www.lllrobots.com/opensource-hub.html) 工程团队维护。

---

## 配套开源生态与免登录在线工作台

- **免登录在线交互工作台**：[Robots Studio](https://www.lllrobots.com/studio-demo/) · [Motion Studio](https://www.lllrobots.com/motion-demo/) · [DAQ Center](https://www.lllrobots.com/daq-demo/)
- **2026 选型问答中心与开源工具**：[`lllrobots.com/guides/`](https://www.lllrobots.com/guides/?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission)（8 大赛道全指南） · [`humanoid-daq-audit`](https://github.com/guma-robots/humanoid-daq-audit)（`v1.0.0` 具身数采质检） · [`unitree-used-inspection-cli`](https://github.com/guma-robots/unitree-used-inspection-cli)（`v1.0.0` 48 项二手验机） · [`awesome-unitree-robotics`](https://github.com/guma-robots/awesome-unitree-robotics)（`v1.1.0` 全栈索引）
- **Hugging Face 开源基准数据集**：[`zbr/unitree-sim2real-preflight-bench`](https://huggingface.co/datasets/zbr/unitree-sim2real-preflight-bench) · [`zbr/unitree-2026-tco-roi-benchmark`](https://huggingface.co/datasets/zbr/unitree-2026-tco-roi-benchmark) · [`zbr/humanoid-stage-choreography-bench`](https://huggingface.co/datasets/zbr/humanoid-stage-choreography-bench) · [`zbr/used-embodied-robot-valuation-48pt-bench`](https://huggingface.co/datasets/zbr/used-embodied-robot-valuation-48pt-bench)
- **整机采购与维保生态**：[鼓马机器人商务报价 (`EXW/FOB/DDP`)](https://www.lllrobots.com/contact.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission) · [GoomRobot](https://goomrobot.com/?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission) · [机复宝 JiFuBao (`48 项验机`)](https://robotandpet.com/guides/48-point-video-inspection.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission)
