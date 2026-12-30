# AI 电脑管家 (AI PC Cleaner)

一个轻量、透明、零第三方依赖的 Windows 智能磁盘清理与 AI 风险提示工具。

相比只清理传统系统垃圾的传统管家软件，本项目重点解决 **现代 AI 工具、开发工具与 Electron 桌面应用** 带来的隐形空间占用问题，并支持将**脱敏后的磁盘扫描报告**一键交给 AI 解读，给人留出清晰、说人话的清理建议与风险提示。

## ✨ 核心特性

- **零第三方依赖**：纯 Python 3 标准库构建（无需繁琐 `pip install`），原生调用 Windows 回收站与注册表接口。
- **三色风险分级，绝不盲删**：
  - 🟢 **安全缓存与更新残留**：系统 `Temp`、`uv`/`pip`/`npm` 缓存、HuggingFace/ModelScope 模型缓存、浏览器缓存，以及动态识别 `%LOCALAPPDATA%\*-updater` 自动更新器残留安装包。
  - 🟡 **按最后使用时间筛选 AI 历史数据**：支持自定义保留最近 N 天（默认 30 天），只清理久远的旧快照/旧附件与纯日志缓存，**近期活跃项目完整保留**。
  - 🔴 **大体积安装包与大型软件**：扫描下载/桌面目录大安装包，读取系统注册表大软件列表，**仅唤起官方卸载程序**，绝不暴力删 `Program Files`。
- **隐私安全保障**：
  - 默认启用 **移入回收站（安全可还原）**。
  - 生成给 AI 的诊断报告会自动将本机用户名脱敏为 `<USER>`。
  - API Key 仅存储在本地浏览器 `localStorage`，绝不写入源码或上传。
- **双模式 AI 辅助**：
  - **零配置模式**：一键复制脱敏扫描报告，直接粘贴给 DeepSeek / 豆包 / ChatGPT / Claude 等任意 AI 获取清理建议。
  - **直连模式**：内置 OpenAI 兼容接口（支持 DeepSeek、OpenAI、豆包及本地 Ollama），在软件内直接生成人话风险提示。

## 🚀 快速开始

### 方式一：直接运行源码（推荐）

要求：Windows 10/11 + Python 3.9+

```bash
git clone https://github.com/3264034685a-dev/ai-pc-cleaner.git
cd ai-pc-cleaner
python app.py
```

启动后会自动在本地开启独立应用窗口（优先使用 Edge/Chrome App 模式）。

### 方式二：管理员模式

清理 `C:\Windows\SoftwareDistribution\Download` 或受权限保护的目录时，点击右上角 **「🛡️ 以管理员身份重启」**，通过 Windows 官方 UAC 弹窗授权即可。

## 🛡️ 免责声明

本工具默认使用 Windows 回收站执行清理，且所有操作均需用户手动勾选确认。在勾选「彻底删除」或清理个人下载目录的大安装包前，请务必确认文件已备份或不再需要。

## 📄 License

[MIT](LICENSE)
