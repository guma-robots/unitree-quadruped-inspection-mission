<div align="center">

<a href="https://github.com/guma-robots/guma-unitree-devkit">
  <img src="https://img.shields.io/badge/%E2%AD%90_Part_of-GUMA_Unitree_Toolkit_(guma--unitree--devkit)-F59E0B?style=for-the-badge" alt="Part of GUMA Unitree Toolkit">
</a>

<h1>Unitree Quadruped Inspection Mission</h1>

<p><strong>Autonomous patrol mission planner, 3D hazard geofences &amp; thermal/gas inspection reporting for Unitree B2, B2-Ex, As2-W &amp; Go2-W quadrupeds.</strong></p>

<p>
  <span>🌎 <strong>English</strong></span> |
  <a href="README_zh.md">🇨🇳 简体中文</a>
</p>

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-2563EB?style=flat-square" alt="License"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <img src="https://img.shields.io/badge/Unitree-B2--Ex%20%7C%20B2%20%7C%20As2--W%20%7C%20Go2--W-0F172A?style=flat-square" alt="Unitree Quadrupeds">
  <a href="https://www.lllrobots.com/studio-demo/?lang=en&utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission"><img src="https://img.shields.io/badge/3D_Sandbox-Try_Free_Online-16A34A?style=flat-square" alt="3D Sandbox"></a>
  <a href="https://github.com/guma-robots/guma-unitree-devkit"><img src="https://img.shields.io/badge/Toolkit-All--in--One_CLI-7C3AED?style=flat-square" alt="GUMA Unitree Toolkit"></a>
</p>

<p>
  <a href="#-live-demos"><strong>Live Demos</strong></a> ·
  <a href="#-quickstart-30-seconds"><strong>Quickstart</strong></a> ·
  <a href="#-supported-unitree-quadrupeds"><strong>Supported Robots</strong></a> ·
  <a href="#-whats-included"><strong>What's Included</strong></a> ·
  <a href="#-guma-robots-studio"><strong>GUMA Robots Studio</strong></a>
</p>

</div>

---

## 🎬 Live Demos

> Click any preview below to watch the full **1080p HD clip**.

<table>
  <tr>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/assets/github-media/vid_as2w_oilfield_mission_1080p.mp4">
        <img src="https://www.lllrobots.com/assets/github-media/gif_as2w_oilfield_mission.gif" width="100%" alt="Unitree As2-W Oilfield Patrol and Sour-Gas Retreat">
      </a><br>
      <strong>Unitree As2-W Oilfield Patrol &amp; Gas Retreat</strong><br>
      <sub>Autonomous wellpad inspection loop with sour-gas hazard avoidance (click for 1080p)</sub>
    </td>
    <td align="center" width="50%">
      <a href="https://www.lllrobots.com/assets/github-media/vid_semantic_map_studio_1080p.mp4">
        <img src="https://www.lllrobots.com/assets/github-media/gif_semantic_map_studio.gif" width="100%" alt="3D Geofence and Multi-Zone Patrol Map in GUMA Robots Studio">
      </a><br>
      <strong>3D Geofences &amp; Multi-Zone Patrol Map</strong><br>
      <sub>Live 3D point cloud, keep-out zones &amp; dock-to-dock routes in GUMA Robots Studio (click for 1080p)</sub>
    </td>
  </tr>
</table>

---

## ⚡ Quickstart (30 Seconds)

Runs out of the box on Python 3.10+ with pure standard library — no heavy installs needed:

```bash
# 1. Install the mission CLI
pip install -e .

# 2. Check a Unitree B2-Ex oilfield patrol route, battery reserve & 3D geofences
unitree-inspection-mission validate-mission examples/oilfield_b2_ex_mission.json

# 3. Audit a substation thermal + SF6 gauge + 4-channel gas report & replay telemetry
unitree-inspection-mission validate-report examples/substation_as2w_report.json
unitree-inspection-mission replay examples/oilfield_b2_ex_mission.json examples/oilfield_replay_nominal.jsonl \
  --reference-now-ms 1770000135000 --max-stale-ms 15000
```

Want to inspect built-in robot limits or test a geofence-breach trace?

```bash
unitree-inspection-mission profiles
unitree-inspection-mission replay examples/oilfield_b2_ex_mission.json examples/oilfield_replay_geofence_breach.jsonl
```

---

## 🤖 Supported Unitree Quadrupeds

<p align="center">
  <img src="https://www.lllrobots.com/assets/github-media/hardware_support_matrix.png" width="100%" alt="Supported Unitree Whole-Robot Matrix">
</p>

| Platform | Typical Industrial Deployment | Built-In Planning Envelope |
| --- | --- | --- |
| **Unitree B2-Ex** | Zone-1 oilfield, chemical plant & explosive-gas patrol | Explosion-proof model check, `1.0 m/s`, `30°` slope, `IP66` |
| **Unitree B2** | Heavy-duty substation, tunnel & factory yard patrol | High-payload dock-to-dock loops & thermal/acoustic inspection |
| **Unitree As2-W** | Wheeled-legged agile industrial & campus inspection | Fast flat-ground patrol (`15 kg` payload cap, `EDU` tier for SDK2) |
| **Unitree Go2-W** | Lightweight indoor/outdoor perimeter & rack checks | Compact agile loops & dock return-home reserve planning |

---

## 🧩 What's Included

| Module | What It Solves |
| --- | --- |
| **`planner.py`** | Validates closed dock-to-dock patrol routes, battery & payload budgets, slope/step/speed envelopes, and Zone-1 `B2-Ex` model eligibility. |
| **`geofence.py`** | Enforces 2D/3D polygon and circular keep-out zones (flare pits, high-voltage bays, H2S areas) — including full transit-segment crossing checks. |
| **`inspection_schema.py`** | Validates thermal cameras, industrial gauge units (`SF6`, pressure, temperature), OCR confidence, calibration dates, and 4-channel gas sensors (`CH4 %LEL`, `H2S`, `CO`, `O2`). |
| **`replay.py`** | Audits recorded JSONL telemetry for clock drift, kinematic speed spikes, geofence breaches, and safe post-abort retreat / E-stop behavior. |
| **`profiles.py` & `cli.py`** | Built-in Unitree quadruped envelopes (`B2`, `B2-Ex`, `As2-W`, `Go2-W`) and a clean JSON CLI (`profiles`, `validate-mission`, `validate-report`, `replay`). |

---

## 🚀 GUMA Robots Studio (Turnkey Fleet Deployment)

<p align="center">
  <img src="https://www.lllrobots.com/assets/github-media/studio_ui_showcase.png" width="100%" alt="GUMA Robots Studio and GUMA Motion Studio Interface">
</p>

Looking for turnkey multi-robot patrol software or genuine Unitree complete robots (**Unitree B2-Ex, B2, As2-W, Go2-W, G1 EDU, H2-X**)?

- **Try the Zero-Login 3D Sandbox**: [GUMA Robots Studio 3D Demo](https://www.lllrobots.com/studio-demo/?lang=en&utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission)
- **Complete-Robot Quotes (Written Quote Within 1 Business Day, EXW / FOB / DDP)**: [Request a Quote](https://www.lllrobots.com/en/contact.html?source=b2-ex&utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission#rfq-form)
- **Shanghai Experience Center**: [Book a Live Demo](https://www.lllrobots.com/en/shanghai-showroom.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-quadruped-inspection-mission) (1F, Bldg 3, Zone B, Lane 188 Yizhou Rd, Shanghai)
- **Direct Desk**: WhatsApp [+86 199 0379 9558](https://wa.me/8619903799558?text=Hi%20GUMA%20Robots%2C%20I%20found%20unitree-quadruped-inspection-mission%20on%20GitHub%20and%20would%20like%20a%20Unitree%20B2-Ex%2FAs2-W%20inspection%20quote.) · Hotline `+86 400-160-6010`

---

## ⚠️ Hardware Safety Note

- All CLI tools run locally on mission/report/telemetry files without commanding physical motors.
- Built-in profiles check **model eligibility and conservative planning envelopes**, not physical site ATEX/IECEx certification — always verify installed robot/payload certificates, OEM datasheets, and an independent hardware E-stop before live hazardous-area deployment.
- Note that `Unitree As2 AIR / PRO` consumer tiers do not support SDK2 secondary development; select `EDU` or industrial editions for custom autonomy.

<details>
<summary><strong>Development &amp; Testing</strong></summary>

```bash
# Run the full offline test suite
PYTHONPATH=src python3 -IB -m unittest discover -s tests -v
```

- **CLI exit codes**: `0` = valid/passed (`validate-report` adds `--fail-on-critical` to fail on critical anomalies), `1` = safety/geofence/schema/telemetry violation, `2` = unreadable/malformed JSON or CLI usage error.
- **Related Ecosystem**: See the all-in-one [**GUMA Unitree Toolkit (`guma-unitree-devkit`)**](https://github.com/guma-robots/guma-unitree-devkit) and [**9-Layer Semantic Map (`unitree-layered-semantic-map`)**](https://github.com/guma-robots/unitree-layered-semantic-map).

</details>

## License

Licensed under the **Apache License 2.0** ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)). Commercial studio and complete-robot terms are outlined in [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md).
