<div align="center">

<h1>Unitree 四足工业巡检任务引擎（<code>v2.0.0</code>）</h1>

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
      <a href="https://www.lllrobots.com/assets/github-media/vid_as2w_oilfield_mission_1080p.mp4">
        <img src="https://www.lllrobots.com/assets/github-media/gif_as2w_oilfield_mission.gif" width="100%" alt="宇树 As2-W 油田巡检与硫化氢避险">
      </a><br>
      <strong>宇树 As2-W 油田巡检与危化退避</strong><br>
      <sub>井场自主巡逻、禁行围栏保护与安全返航（点击看 1080P）</sub>
    </td>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/assets/github-media/vid_semantic_map_studio_1080p.mp4">
        <img src="https://www.lllrobots.com/assets/github-media/gif_semantic_map_studio.gif" width="100%" alt="3D 电子围栏与多区巡检地图">
      </a><br>
      <strong>3D 电子围栏与多区巡检地图</strong><br>
      <sub>禁行多边形、限速警戒区与充电闭环（点击看 1080P）</sub>
    </td>
  </tr>
</table>

<p>
  <strong>工业四足巡检真机实拍总览（1080P · 34.5 秒 · 纯英文技术标注）：</strong>
  <a href="https://www.lllrobots.com/assets/github-media/vid_quadruped_industrial_inspection_en_1080p.mp4">观看 1080P 真机实拍（MP4）</a>
  &mdash; 宇树 As2-W / B2 / B2-Ex 油田与变电站现场巡检、二开型号边界（<code>As2 X/EDU</code> vs. <code>AIR/PRO</code>）及 <a href="https://github.com/guma-robots/guma-robots-studio"><code>GUMA Robots Studio</code></a> <code>L0–L6</code> 三维语义地图与 5 类虚拟安全围栏。
</p>

</div>

## ⚡ 3 秒极速运行（数字孪生巡检控制台 + Nav2 航点导出）

纯 Python `3.10+` 标准库零重依赖（`dependencies = []`，无需 PyYAML 或 Node 编译）：

```bash
pip install --no-deps git+https://github.com/guma-robots/unitree-quadruped-inspection-mission.git@v2.0.0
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

## 🔐 本地安全与现场安全说明

- `inspection-mission serve` 严格仅绑定 IPv4 回环地址（`127.0.0.1`，`localhost` 自动规范化为 `127.0.0.1`；远程查看请走 `ssh -L 8890:127.0.0.1:8890` 或 TLS 反向代理）。配置 `--auth-token` 时，页面壳（`/`）与轻量状态探针（`/api/v1/health`）保持可访问用于 UI 引导，其余状态/导出/SSE/控制接口均强制校验 **`Authorization: Bearer` 请求头鉴权**。
- 仿真器仅在本地运行，不下发任何真机电机指令；真机进入防爆或高压现场前须独立核验防爆资质、原厂手册与独立硬件急停。

## 开源协议与维护方

基于 **Apache License 2.0** 开源（[`LICENSE`](LICENSE)、[`NOTICE`](NOTICE)），由 [上海鼓马机器人有限公司（GUMA Robots）](https://www.lllrobots.com/opensource-hub.html) 工程团队维护。
