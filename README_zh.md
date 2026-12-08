<div align="center">

<a href="https://github.com/guma-robots/guma-unitree-devkit">
  <img src="https://img.shields.io/badge/%E2%AD%90_%E9%9A%B6%E5%B1%9E%E6%97%97%E8%88%B0%E6%80%BB%E4%BB%93-GUMA_Unitree_Toolkit_(guma--unitree--devkit)-F59E0B?style=for-the-badge" alt="隶属 GUMA Unitree Toolkit">
</a>

<h1>Unitree 四足工业巡检任务引擎</h1>

<p><strong>面向宇树 B2 / B2-Ex / As2-W / Go2-W 的自主巡检航线规划、3D 危险区域电子围栏与红外/气体/表计报告校验工具。</strong></p>

<p>
  <a href="README.md">🌎 English</a> |
  <span>🇨🇳 <strong>简体中文</strong></span>
</p>

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-2563EB?style=flat-square" alt="License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <img src="https://img.shields.io/badge/Unitree-B2--Ex%20%7C%20B2%20%7C%20As2--W%20%7C%20Go2--W-0F172A?style=flat-square" alt="宇树工业四足">
  <img src="https://img.shields.io/badge/Geofence-2D%2F3D_Safety-16A34A?style=flat-square" alt="2D/3D 电子围栏">
</p>

</div>

---

## 🎬 真机与工业场景实演

> 点击下方任意动图可直接观看 **1080P 高清视频**。

<table>
  <tr>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/assets/github-media/vid_as2w_oilfield_mission_1080p.mp4">
        <img src="https://www.lllrobots.com/assets/github-media/gif_as2w_oilfield_mission.gif" width="100%" alt="宇树 As2-W 油田巡检与硫化氢避险">
      </a><br>
      <strong>宇树 As2-W 油田巡检与危化退避</strong><br>
      <sub>井场自主巡逻与有毒气体围栏联动（点击看 1080P）</sub>
    </td>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/assets/github-media/vid_semantic_map_studio_1080p.mp4">
        <img src="https://www.lllrobots.com/assets/github-media/gif_semantic_map_studio.gif" width="100%" alt="GUMA Robots Studio 3D 电子围栏与巡检地图">
      </a><br>
      <strong>3D 电子围栏与多区巡检地图</strong><br>
      <sub>GUMA Robots Studio 实时点云、禁行围栏与充电闭环（点击看 1080P）</sub>
    </td>
  </tr>
</table>

---

## ⚡ 30 秒快速上手

纯 Python 3.10+ 标准库实现，装完即跑：

```bash
# 1. 本地安装命令行工具
pip install -e .

# 2. 校验宇树 B2-Ex 一区油田巡检航线、电量余量与 3D 电子围栏
unitree-inspection-mission validate-mission examples/oilfield_b2_ex_mission.json

# 3. 校验变电站红外测温 + SF6 表计 + 四合一气体报告，并回放遥测轨迹
unitree-inspection-mission validate-report examples/substation_as2w_report.json
unitree-inspection-mission replay examples/oilfield_b2_ex_mission.json examples/oilfield_replay_nominal.jsonl \
  --reference-now-ms 1770000135000 --max-stale-ms 15000
```

---

## 🤖 支持的宇树整机平台

<p align="center">
  <img src="https://www.lllrobots.com/assets/github-media/hardware_support_matrix.png" width="100%" alt="宇树全系整机支持矩阵">
</p>

- **Unitree B2-Ex**：石化油田一区、危化品园区与易燃易爆环境防爆巡检（内置防爆机型匹配与 `1.0 m/s / 30° / IP66` 规划包络）
- **Unitree B2**：重载变电站、地下管廊与大型工业园区全天候自主巡逻
- **Unitree As2-W**：轮足高速机动巡检（`15 kg` 负载上限；注意仅 `EDU` 及行业版支持 SDK2 二次开发，`As2 AIR / PRO` 不支持二开）
- **Unitree Go2-W**：轻量化室内外机房与园区例行巡检

---

## ⚠️ 现场安全说明

- 本仓库全部命令均在本地离线运行，不会下发任何电机控制指令。
- 内置机型包络仅用于**任务规划阶段的机型准入与几何预检**，不能替代现场防爆（ATEX/IECEx）资质核验与独立硬件急停开关；真机进场前必须独立核验设备防爆证、原厂参数表与现场安全距离。

<details>
<summary><strong>开发与本地测试</strong></summary>

```bash
PYTHONPATH=src python3 -IB -m unittest discover -s tests -v
```

完整工具链请参阅旗舰总仓 [**GUMA Unitree Toolkit (`guma-unitree-devkit`)**](https://github.com/guma-robots/guma-unitree-devkit)。

</details>

## 开源协议与维护方

基于 **Apache License 2.0** 开源（[`LICENSE`](LICENSE)、[`NOTICE`](NOTICE)）。  
由 [GUMA Robots](https://www.lllrobots.com/) 维护 — 商业控制台与动作工具：GUMA Robots Studio & GUMA Motion Studio（可选商业条款见 [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md)）。
