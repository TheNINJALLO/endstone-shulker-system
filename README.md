> Compatibility build **0.2.4** targets **Endstone 0.11.19 / BDS 1.26.71.1**, protocol **2259**, API level **0.11**. Use **BlockData 0.6.13** on Linux x86-64 with CPython **3.14** for the required native integration. Preserve configuration and player data. Earlier validation records apply to their original builds.

<!-- endstone-professional-header:start -->
<p align="center">
  <img src="docs/assets/banner.svg" width="100%" alt="Endstone Shulker System &mdash; Shulker Studios management platform">
</p>

<p align="center">
  <a href="https://github.com/TheNINJALLO/endstone-shulker-system/actions/workflows/wheel-release.yml"><img alt="Build" src="https://img.shields.io/github/actions/workflow/status/TheNINJALLO/endstone-shulker-system/wheel-release.yml?branch=main&amp;style=for-the-badge&amp;logo=githubactions&amp;logoColor=white&amp;label=Build"></a>
  <a href="https://github.com/TheNINJALLO/endstone-shulker-system/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/TheNINJALLO/endstone-shulker-system?display_name=tag&amp;style=for-the-badge&amp;label=Release"></a>
</p>

<p align="center">
  <img alt="Endstone 0.11.19" src="https://img.shields.io/badge/Endstone-0.11.19-52b7a8?style=flat-square">
  <img alt="API 0.11" src="https://img.shields.io/badge/API-0.11-63b8ff?style=flat-square">
  <img alt="BDS 1.26.71.1" src="https://img.shields.io/badge/BDS-1.26.71.1-8b7dff?style=flat-square">
  <img alt="Python >=3.11" src="https://img.shields.io/badge/Python-%3E=3.11-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white">
</p>

<p align="center">
  <strong>Shulker Studios management platform.</strong>
</p>

<p align="center">
  <a href="#what-it-does">What it does</a> &bull;
  <a href="#how-to-use">How to use</a> &bull;
  <a href="#commands-and-permissions">Commands</a> &bull;
  <a href="#install">Install</a> &bull;
  <a href="https://github.com/TheNINJALLO/endstone-shulker-system/releases">Releases</a>
</p>

## Overview

Shulker Studios management platform. This release is aligned with Endstone 0.11.19 and Minecraft Bedrock Dedicated Server 1.26.71.1, and is distributed as a Python wheel for direct installation in an Endstone server.

## What it does

- Scans server content packs and serves a Shulker Studios administration dashboard.
- Authors all 27 shulker slots through the native BlockData service, verifies the result, and delivers the resulting item without a helper behavior pack.
- Schedules and queues player rewards with atomic, persistent delivery tracking.
- Polls Tebex for purchases and turns approved packages into in-game deliveries.

## How to use

1. Install a BlockData build that matches Endstone `0.11.19` and BDS `1.26.71.1`, then install Shulker Studios and restart the server.
2. Store the Tebex secret only in the local runtime configuration and restrict dashboard port `9020` (or your configured port) at the firewall/reverse proxy.
3. Use the dashboard to scan content and test a delivery with a staging package.
4. Configure Tebex to execute `/shulkertebex <player> <package_name>` through the server console only.

## Commands and permissions

| Command / usage | What it does | Access |
|---|---|---|
| `/shulkertebex <player> <package_name>` | Handle Tebex donations and deliveries | Server console only |

## Compatibility

| Component | Supported version |
|---|---|
| Endstone | `0.11.19` |
| Endstone API | `0.11` |
| Bedrock Dedicated Server | `1.26.71.1` |
| Python | `>=3.11` |
| BlockData | Exact adapter with `block_entity_nbt`, `item_user_nbt`, and `inventory` capabilities |
| Plugin release | `v0.2.4` |

## Install

Install the matching [BlockData 0.6.13](https://github.com/TheNINJALLO/endstone-blockdata-api/releases/tag/v0.6.13) inspector bundle wheel first. Then download the Shulker Studios wheel:

```bash
gh release download v0.2.4 --repo TheNINJALLO/endstone-shulker-system --pattern "*.whl"
```

Copy both wheels into the server's `plugins/` directory, remove older wheels for either plugin, and restart Endstone. Shulker Studios declares `blockdata_api` as a hard dependency and will not enable before it.

> [!IMPORTANT]
> Use Endstone `0.11.19` with BDS `1.26.71.1`. Back up worlds and plugin data before upgrading a production server.

## Configuration and secrets

Runtime databases, logs, local `.env` files, server directories, and root `config.toml` files are excluded from source releases. When an example configuration is provided, copy it locally and keep live tokens, passwords, webhook URLs, and server identifiers out of Git.

## Release automation

Every `v*` tag runs [the wheel release workflow](.github/workflows/wheel-release.yml), builds the package in a clean GitHub runner, stores the wheel as a workflow artifact, and attaches it to the matching GitHub release.
<!-- endstone-professional-header:end -->
