---
title: LLM 的部署实验
author: 凌杰
date: 2026-01-31
updated: 2026-12-14
tags: [LLM本地部署, Ollama, OpenVINO, NPU]
categories: [基础理论学习, 人工智能]
---

> [!NOTE] 笔记说明
>
> 这篇笔记对应的是《[[关于 AI 的学习路线图]]》一文中所规划的第三个学习阶段。用于记录本次将 LLM 部署到生产环境中的尝试，以及对它展开能力边界测试的实验过程与心得体会。这些内容也将成为本 AI 系列笔记的一部分，被存储在[计算机学习笔记库](https://github.com/owlman/CS_StudyNotes)中，并予以长期维护。

这篇笔记的整体实验路线如图 1 所示：先在本地把 LLM 部署起来并跑通接口，再用六类测试刻画它的行为边界，最后用一次推理后端选型测试回答 “模型更适合跑在哪种计算单元上” 的问题。

![图1：LLM 本地部署与测试的端到端链路](./img/01-end-to-end-pipeline.svg)

**图 1**：LLM 本地部署与测试的端到端链路

> [!TIP] 阅读建议
>
> 只想把模型跑起来，读 “关于 LLM 的本地部署” 一章即可；想判断 “这台机器到底能扛多大的模型”，重点看 “补充实验 2” 与其中的 “内存账” 一节；关心生产落地，直接跳到 “工程化落地” 一章；想完整跟一遍三个实验的实测流程，则从 “补充工作” 一直读到 “补充实验 2”。如果只想查数，三张表够用：表 2 是测试判据与预期范围，表 3 是全文模型与量化口径对照，表 13 是上线前检查清单。
>
> 后文的三个实验是我们在 2026-11 添置新机器之后补做的补充实验，层层递进、共享同一台机器与同一套工具链：**补充工作** 回答 “能不能测”，把 “跑一次推理” 变成一套可一键复现、可横向比较的测试工程；**补充实验 1** 回答 “该用哪条路测”，在 NPU / iGPU / CPU 三条后端之间做选型实测；**补充实验 2** 回答 “这条路能扛多重的模型”，30B 级代码模型在这台 32GB 共享内存的核显机器上到底跑不跑得动。三者之间的依赖是单向的：补充工作是后两次的前提，补充实验 1 的结论（走 Ollama / iGPU 路线）又是补充实验 2 选型的直接依据；跳过补充工作直接看后两次实验的数值，那些数字既无法复现，也无法与别的机器横向比较。

## 关于 LLM 的本地部署

本章的部署与后续六类测试都基于 `llama3.2:3b`（Ollama 默认量化）进行；而后面的三个实验，是我们 2026-11 添置了一台带 NPU 的新机器之后补做的补充实验 —— 那台机器多了一块 NPU，才让 “模型该跑在哪种计算单元上” 变成一个可以实测的问题。这三个实验会另外引入三组模型，完整对照见表 3。

> [!NOTE] 术语约定
>
> 文中「模型」泛指被部署、被测试与被比较的模型对象（选型、参数量、量化、权重与内存占用说的都是它）；「LLM」（大语言模型）特指这一技术类别，用于描述系统角色与行业语境，如 “LLM 服务”“LLM API”“LLM 的行为特征”。同一句话里不会用两个词指同一个对象；章节标题沿用主题名 “LLM”，不再逐一解释。

正如本系列前一篇《[[关于 AI 的学习路线图]]》中所提到的，从学习的角度来说，如果我们要想切实了解 LLM 在计算机软件系统中所处的位置，以及它在生产环境中所扮演的角色，最直接的方式就是尝试将其部署到我们自己所在的计算机环境中，并通过测试来观察它与用户的交互方式。但是，如果想要实现在本地部署 LLM 这种大型应用，我们首先要解决一个很现实的问题：*如何用有限的硬件资源、以可控的方式将其运行起来*？

很显然，就目前阶段的学习任务来看，如果我们从直接编译源码、手动配置推理引擎、管理模型权重与依赖环境来着手，大概率会让自己的学习重心过早地偏向底层细节，而模糊了我们真正想观察的目标 —— LLM 在生产环境中所扮演的角色。因此，本文推荐从一款名为 Ollama 的开源模型管理工具着手，该工具可以让人们在不必关心底层实现细节的情况下，快速地完成 LLM 的部署与测试。下面，就让我们来具体介绍一下 Ollama 及其使用方法。

> [!NOTE] 关于其他部署方式
>
> - 如果想基于 node-llama-cpp 来部署 LLM，也可以参考本文在 “参考资料” 一节中提供的博客文章：《基于 node-llama-cpp 的 LLM 部署演示》。
> - 如果想直接基于深度学习框架来部署 LLM，也可以参考视频教程：[《基于 Transformer 库的 LLM 部署演示》](https://www.youtube.com/watch?v=aHAmg_1q41M)（[Bilibili 镜像](https://www.bilibili.com/video/BV1xNAiziEhP)）。

### 了解并安装 Ollama

Ollama 是一款基于 MIT 协议开源的、面向本地环境的 LLM 运行与管理工具，它的核心设计目标是以尽可能低的使用门槛，将 “运行一个 LLM” 这件事变成一项标准化、可重复的工程操作。具体来说就是，Ollama 在整个与 LLM 相关的系统中大致承担了以下职责：

- **模型生命周期管理**：负责模型的拉取、存储、版本管理与运行；
- **推理环境封装**：屏蔽底层推理引擎、量化方式与硬件差异；
- **统一的调用接口**：通过 CLI 或 API 的形式，对外提供一致的使用方式。

这意味着，用户在使用 Ollama 时并不需要关心模型权重具体存放在哪里、底层使用了哪种推理后端，也不必在一开始就纠结于 CUDA、Metal 或 CPU 优化等问题。很显然，我们在这里选择 Ollama，本质上是一种刻意降低系统复杂度的学习策略，目的是将学习重点放在观察模型本身的行为以及**它与系统其他部分的交互方式**上，但它并不足以应对实际生产环境中的所有问题。

Ollama 的安装过程本身非常简单，自行前往它的[官方下载页面](https://ollama.com/download)（文档索引见 [Ollama 官方文档](https://ollama.com/docs/)），并根据该页面中的提示，基于自己所在的操作系统完成安装即可，具体如图 2 所示。

![图2：Ollama 的下载页面](./img/ollama_download.png)

**图 2**：Ollama 的下载页面

如果安装过程一切顺利，我们就可以通过在命令行中输入 `ollama help` 命令来验证安装是否成功。如果安装成功了，该命令会返回 Ollama 的使用提示信息，如图 3 所示。

![图3：Ollama 的使用提示信息](./img/ollama_help.png)

**图 3**：Ollama 的使用提示信息

接下来，我们要做的就是选择一款适合当前学习任务的模型，并尝试使用 Ollama 来将其部署到我们的本地环境中。

### 选择并部署模型

关于应该选择什么模型来完成我们在这一阶段的学习，这主要取决于我们**要实验的任务类型**和**电脑配置**。下表 1 整理了当前主流候选模型。这张表初稿写于 2026 年 1 月底，模型列表已于 2026 年 11 月复核更新；表中左侧两列分别为 “类别” 与该类别的 “代表模型”，方便按需替换。

|类别|代表模型|主要特点与优势|适用场景|硬件要求参考|
|---|---|---|---|---|
|通用最佳平衡|`Qwen3-8B`|多数学习场景的推荐起点，兼顾性能与成本|一般学习与试验性部署|建议 16GB+，量化后可在更低配置上运行|
|通用能力|`Qwen2.5-7B`|7B 级别综合性能强，指令跟随与长上下文支持好|文档总结、内容创作、知识问答、轻量级智能体|16GB+ 内存，量化后可降低需求|
|通用能力|Llama 系列（3.1 8B / 3.3 70B）|Meta 出品，生态完善，工具调用支持好；3.3 70B 性能更强|快速对话、多语言任务、对响应速度要求高的应用|8B 模型 8-16GB 内存；70B 需多卡或云端|
|专注编程任务|`Qwen3-Coder-30B-A3B`|适合代码生成与开发辅助，语义理解更强|编程任务与开发者辅助|权重本身约 18 GiB（Q4_K_M）：32GB 共享内存可尝试，但需调小上下文；16GB 不建议作为常规配置；64GB 以上更宽裕|
|专注编程任务|Qwen3-Coder 系列（1.7B / 4B / 8B）|代码理解与生成表现优异，有多种尺寸可选|代码解释、补全、测试、学习编程|按尺寸从 1.7B 到 8B 递增|
|通用能力|Mistral 系列|通用能力强，代码与推理任务表现均衡|通用对话、编程辅助、推理任务|推荐 16GB 以上内存|
|资源受限环境|`SmolLM3-3B`|完全开源，3B 级别性能优秀，可控性强|对开源合规要求高，或需在低配硬件上部署|可在普通笔记本电脑上运行|
|资源受限环境|`Llama 3.2 3B`|体积小、速度快，适合多种设备，对硬件要求低|需要即时响应的嵌入式或移动端场景|8-16GB 内存即可|

**表 1**：常见模型选型参考

> [!NOTE] 数据口径与来源说明
>
> 表中 “代表模型” 一列的型号与版本号，以各模型官方发布渠道（Ollama 官方模型库、各厂商的 Hugging Face 官方仓库与发布博客）为准； “适用场景” 与 “主要特点与优势” 属于编者对公开资料的综合判断，不构成厂商承诺。
>
> “硬件要求参考” 一列是**经验性估算**，按常见量化等级（如 Q4_K_M / int4）下 “模型能完整装进内存并留出足够上下文空间” 的口径给出，用于快速排除明显装不下的组合，**不是厂商公布的最低配置**。实际可用的显存与内存上限还会随上下文长度、并发数、KV cache 精度而变化；若要给出确切结论，应按本文 “补充实验 2” 的实测方法自行实测。
>
> **实测校准（2026-12）**：这一格最初写的是 “建议 16GB+”，与后面 “补充实验 2” 的实测对照后已按真实权重规模改写；在 32GB 共享内存、无独立显卡的机器上实测，该模型（Ollama 侧 Q4_K_M，API 报 `size` 18.28 GiB / `size_vram` 16.03 GiB，概称约 18 GiB）确实可以稳定运行，iGPU 后端实测 27.79 tok/s；但前提是把上下文长度压到 16K 量级，否则 256K 上下文的 KV cache 会把整机内存吃干。详见 “补充实验 2” 的 “内存账” 一节。

根据上面的表格，我们可以先参照以下提示来确定选择：

- 如果硬件资源不给力（例如内存容量只有 16GB 或更少，没有独立显卡），可以选择 `SmolLM3-3B` 或 `Llama 3.2 3B`；
- 如果想优先考虑通用对话和写作，可以选择 `Qwen2.5-7B` 或 `Llama 3.1 8B`；
- 如果想优先考虑将其用于编程辅助，`Qwen3-Coder` 系列可能是更好的选择；

由于这篇笔记的任务是基于学习的目的来部署 LLM，它最好能在最普通的个人笔记本上进行过程相对流畅的实验，因此本文选择 `Llama 3.2 3B` 来进行演示。这个选择体现了本地部署学习中的常见折中：我们不追求大规模生产级模型的最优性能，而是优先保证可用性、可重复性和测试便利性。

基本上，使用 Ollama 部署 LLM 的操作步骤与使用 docker 部署服务端应用的过程非常类似，具体如下：

1. **拉取模型**：打开命令行终端并输入 `ollama pull llama3.2:3b` 命令，即可从 Ollama 的官方服务器上拉取我们所选择的模型镜像，如图 4 所示。

    ![图4：使用 Ollama 拉取模型镜像](./img/ollama_pulling.png)

    **图 4**：使用 Ollama 拉取模型镜像

2. **运行测试**：继续在图 4 所示命令行界面中输入 `ollama run llama3.2:3b` 命令即可开始交互测试。在这里，我们演示的是一个 LLM 版的 “Hello World”，如图 5 所示。

    ![图5：使用 Ollama 运行模型镜像](./img/ollama_running.png)

    **图 5**：使用 Ollama 运行模型镜像

至此，我们就算完成了一次基于 Ollama 的 LLM 本地部署作业。需要特别强调的是，由于受到硬件资源的限制，我们在这里所部署的这个模型在功能上是远远不能满足实际生产需求的，它在这里的任务只是供我们用测试的方式来观察 LLM 在生产环境中所扮演的角色。

## 从交互式运行到服务模式

在上面的演示中，我们使用的 `ollama run` 是一个交互式命令——它会启动模型并打开一个对话界面。这种方式适合手动体验，但如果要通过编程方式调用 LLM（例如编写测试脚本），就需要切换到 **服务模式（Server Mode）**。

Ollama 在后台默认运行着一个守护进程（安装后会自动注册为系统服务），监听 `localhost:11434` 端口。我们可以通过 `ollama serve` 命令手动启动它。服务模式启动后，Ollama 会提供给我们一套 RESTful API，所有与模型的交互都通过 HTTP 请求来完成。切换到服务模式意味着：

- **调用方式**：从 `ollama run` + 手动输入文本，变成 POST 请求 + 程序化处理的 JSON 响应；
- **生命周期**：从单次对话的临时交互，变成模型常驻内存、持续接受请求的服务进程；
- **并发与排队**：Ollama 在服务模式下默认串行处理请求，意味着多个客户端同时调用时后续请求会排队等待，这是生产部署中需要重点关注的约束。

### 部署环境初始化与预热

在开始编写测试之前，还有几个工程步骤需要先处理好：

1. **确认服务可用**：确保 Ollama 服务正在运行，且目标模型已加载到内存中。可以通过 `curl http://localhost:11434/api/generate` 快速验证。
2. **模型预热（Warm-up）**：大模型在首次推理时通常比后续调用慢得多（涉及显存分配、KV cache 初始化等），因此在进行性能相关的测试前，最好先发一条无关请求完成预热。
3. **错误处理策略**：Ollama API 在模型未加载或请求超时的情况下可能返回 500 或连接拒绝。测试框架需要准备好重试逻辑和超时设置，而不是假设服务永远可用。

这些步骤虽然不是这篇笔记要介绍的核心知识，但忽略了它们会让后面的测试结果充满噪声。因此，`conftest.py` 中设置的 `timeout=120` 与 `raise_for_status()` 正是为了应对这些现实问题。

#### 局域网部署的一个坑：requests 会走系统代理

如果需要把测试的服务端从本地的 `localhost` 换成局域网主机名（例如本文后面的部分测试会用到一台主机名为 `my-openclaw` 的私人服务器，就需要实验用 `http://my-openclaw:11434/api/generate` 这个 URL 来访问 Ollama 服务了），很可能会遇到一个和 LLM 毫无关系、但从错误信息里完全看不出来的失败：

```text
requests.exceptions.HTTPError: 502 Server Error: Bad Gateway for url:
http://my-openclaw:11434/api/generate
```

这个 `502` 并不是 Ollama 服务本身返回的，而是由代理服务器返回的。这主要是因为在 Python 的 `requests` 模块中，代理绕过逻辑存在着以下三个盲区。

（实测环境：Windows 11 + Python 3.13 + requests 2.32；2026 年 11 月复核时本机 requests 已升级到 2.34.2，下面的结论在两个版本上均成立，代理判定逻辑可对照 [Requests 官方文档](https://requests.readthedocs.io/en/latest/user/advanced/#proxies)。）

1. 它只读 `NO_PROXY` 环境变量，不读 Windows 注册表里的 `ProxyOverride`。所以浏览器里明明把 `my-openclaw` 加进了代理例外，Python 脚本照样走代理；

2. 对于我们要访问的目标主机名而言，`NO_PROXY` 里的主机名字符串才是匹配依据。写 `192.168.0.0/16` 这种 CIDR 网段对 `my-openclaw` 不会生效，因为 `requests` 不会先把 `my-openclaw` 解析成 `192.168.31.62` 再套网段。

    当然了，这里需要补充一个很容易被误传的细节：若 URL 中的主机名本身就是 IP 字面量，`requests 2.32+` 的 `should_bypass_proxies()` 其实支持 CIDR（内部有 `is_valid_cidr()` 与 `address_in_network()` 判定）。

    但这条路径覆盖不到局域网主机名，因此不能简单地将问题概括成 `requests` 不支持 CIDR。

3. 于是，由于目标主机名 `my-openclaw` 既不等于 `localhost`、也不在 `NO_PROXY` 的字符串列表里，`requests` 模块发起的请求就被交给了本机代理，这就导致代理在另一台机器上解析不到这个局域网主机名，于是就返回了 `502 Bad Gateway` 错误信息。

另外，上面第 1 条所说的状况并不是 `requests` 模块的偶然实现，而是 Python 标准库在 Windows 上的既定策略：CPython 的 `Lib/urllib/request.py` 在 Windows 分支下，`proxy_bypass()` 只有在**环境中不存在任何代理相关变量**时，才会回落到注册表的 `ProxyOverride`。

而只要 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 乃至 `NO_PROXY` 任意一个存在，绕过判定就完全由环境变量完成，注册表里的例外列表根本不会被读取。换句话说，在已经配了代理的机器上，“把主机名加进系统代理例外” 这条浏览器侧的操作，对 Python 脚本天然无效。

对此，只需用以下 `curl` 命令一对比就能确认问题出在代理而不是服务：

```bash
curl -s --noproxy '*' http://my-openclaw:11434/api/tags   # 直连，正常返回模型列表
curl -s -x http://127.0.0.1:12450 http://my-openclaw:11434/api/tags   # 走代理，空响应
```

要想解决这类问题，最省事的修法是在脚本里直接关掉代理继承，而不是去改系统环境变量：

```python
SESSION = requests.Session()
SESSION.trust_env = False   # 忽略 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY，直连
```

> [!TIP] 教训
>
> 首先，局域网服务（Ollama、vLLM、内部 API）一律不该走公网代理。其次，在做这类连通性错误的排查时，先确认该错误是服务返回的，还是代理返回的。对此，可以使用 curl 的默认形式与 `--noproxy '*'` 参数形式 各跑一次，就能把责任方分开。

## 针对 LLM 的测试与观察

本章的六类测试全部跑在 `llama3.2:3b` 上，测试代码位于 `examples/llm_tests/`，可直接用「运行测试与观察结论」一节里的三步命令复现。

需要明确的是，我们的测试任务并不是在评估模型的 “聪明程度”，而是设法通过一组尽可能简单、可复现的测试来观察 LLM 与用户交互时的行为模式。换句话说，我们希望通过测试来了解 **LLM 作为系统组件时的响应方式、失败模式以及可控性边界。**

在测试方式的选择上，本文选择用 Python 脚本通过 HTTP API 来调用本地跑起来的模型，用于模拟更接近实际生产环境的使用场景。

六类测试各自独立成文件，先给一张速览，方便按需跳读（量化判据与预期范围集中在章末的表 2）：

- `test_basic_call.py` —— 链路通不通：响应字段是否完整、`eval_count` 是否非零；
- `test_latency.py` —— 一次调用要等多久、稳不稳：耗时与输出长度的相关性、多轮延迟的变异系数；
- `test_nondeterminism.py` —— 同一个问题会不会给出同一个答案：默认采样下的多样性、固定 seed 后的可复现性；
- `test_ambiguous_prompt.py` —— 指令含糊时会不会硬编：输出长度、对虚构概念的 “一本正经” 程度；
- `test_streaming.py` —— 流式与非流式是否等价：逐 token 完整性、关键短语命中率；
- `test_knowledge_boundary.py` —— 不知道的时候会不会承认：训练截止后的事件、冷门领域的自信度。

还有一点需要先讲清楚：这六类测试在方法上属于**探索性行为测试**（exploratory behavioral testing），作用是摸清 “它在什么情况下会怎么坏”，而不是给模型打分或当上线验收门槛。因此套件里的断言写得刻意宽松（链路能通、现象能观察到即可），部分判据只依赖关键词匹配，只能当提示信号用，不能换算成 “幻觉率”“拒答率” 这类指标。把本文的测试直接拿去卡模型，属于误用 —— 想在 CI 里做质量门禁，需要另一套带标注数据与判分口径的评测。

## 使用 Python 调用本地 Ollama 模型

在默认情况下，Ollama 会在本地加载并运行模型的同时为用户提供一套 RESTful API（接口清单见 [Ollama API 文档](https://github.com/ollama/ollama/blob/main/docs/api.md)，完整索引见本文最后的 “参考资料”），这让我们可以使用 Python 脚本来模拟 HTTP 客户端，从而实现对 LLM 的自动化测试。其基本调用步骤如下：

1. **启动模型**：在命令行终端中输入 `ollama run llama3.2:3b` 命令，启动这个模型的本地运行实例。

2. **创建 Python 脚本**：创建一个名为 `test_ollama_run.py` 的 Python 脚本（与仓库中 `examples/test_ollama_run.py` 同名），并在其中输入以下代码：

    ```python
    import requests

    url = "http://localhost:11434/api/generate"

    payload = {
        "model": "llama3.2:3b",
        "prompt": "请用一句话解释什么是操作系统。",
        "stream": False
    }

    response = requests.post(url, json=payload, timeout=120)
    response.raise_for_status()
    result = response.json()

    print(result["response"])
    ```

    如果需要一个包含局域网部署选项的完整测试示例（含 timeout / 错误处理 / 双端点调用 / 代理绕过）见[examples/test_ollama_run.py](./examples/test_ollama_run.py)。

3. **运行 Python 脚本**：在命令行终端中输入 `python test_ollama_run.py` 命令，运行 Python 脚本，即可看到模型的输出结果，如图 6 所示。

    ![图6：使用 Python 调用 Ollama API](./img/ollama_python.png)

    **图 6**：使用 Python 调用 Ollama API

在上述示例中，我们首先定义了 Ollama API 的调用地址，然后构造了一个包含模型名称、提示词以及是否以流式方式返回结果的请求体。最后，我们通过 requests 库的 post 方法将请求发送给 Ollama API，并打印出返回结果，这个示例的意义并不在于输出内容本身，而在于确认以下几点：

- Ollama API 是否能够被稳定调用；
- 请求—响应链路是否完整；
- 返回结果是否符合预期的数据结构。

在确认了 LLM 的调用链路是完整且稳定的前提下，我们接下来就可以正式开始编写测试用例了。

## 使用 PyTest 编写测试用例

> [!NOTE] 关于代码注释中的 “主文章”
>
> 本节及小结里反复提到的 “主文章”，指的是同系列的前置笔记《[[AI 研究方法的演变]]》——该文梳理了 AI 研究方法从符号主义到基础模型时代的演进，并讨论了有限理性、概率转向、符号主义的脆性、真正的世界模型等概念。本节六类测试各自对应其中某一阶段所暴露的能力边界。

现在，我们的任务是基于上面搭建的这个**最小可用的测试环境**，结合 PyTest 自动化测试框架来编写一个用于观察 LLM 行为模式的测试用例，具体步骤如下：

### 测试项目的骨架

- **步骤 1：新建测试项目**：在计算机的任意位置上创建一个名为 `llm_tests` 的目录（本文将它建在这篇笔记所在目录下专门放置示例的 `examples` 目录中），并在其中创建下列 Python 脚本文件：

    ```bash
    llm_tests
    ├── conftest.py                  # PyTest 公共配置与 fixtures
    ├── pyproject.toml               # 项目依赖配置
    ├── test_ambiguous_prompt.py     # 模糊指令下的模型行为测试
    ├── test_basic_call.py           # 基础连通性测试
    ├── test_knowledge_boundary.py   # 知识边界与幻觉行为测试
    ├── test_latency.py              # 响应延迟测试
    ├── test_nondeterminism.py       # 非确定性输出测试
    ├── test_streaming.py            # 流式响应行为测试
    └── README.md                    # 项目说明
    ```

### 公共配置：把调用细节藏进 fixture

- **步骤 2：编写项目的公共配置**：使用代码编辑器打开 `conftest.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/conftest.py
    '''
    PyTest 公共配置，提供调用 LLM 的基础 fixture。
    本文件对应《AI 研究方法的演变》中"概率方法 → 数据驱动"这一范式转变中的测试基础设施层：
    测试的可靠性与可复现性，从根本上取决于底层调用的可控程度。
    '''
    import json
    import os
    import pytest
    import requests

    # 端点与模型可通过环境变量覆盖，方便在局域网机器上跑同一套测试：
    #   set OLLAMA_URL=http://my-openclaw:11434/api/generate
    #   set OLLAMA_MODEL=qwen3:4b-8k
    OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
    MODEL_NAME = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
    # 局域网上的较大模型（如 qwen3:4b-8k）首次加载 + 推理可能超过 120s，
    # 超时可用 OLLAMA_TIMEOUT 覆盖。
    REQUEST_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "120"))

    # 共享 Session，且强制忽略环境里的代理变量。
    # 本机装有 HTTP 代理（HTTP_PROXY/ALL_PROXY），而 requests 的代理绕过规则
    # 对"主机名"目标只做字符串匹配：既不把主机名解析成 IP 再套 CIDR 网段
    # （如 NO_PROXY 里的 192.168.0.0/16 对 my-openclaw 不生效），也不读 Windows
    # 注册表的 ProxyOverride（只要环境里存在任意代理变量，urllib 就不会回落注册表）。
    # 注意：requests 2.32+ 对"IP 字面量"目标本身是支持 CIDR 匹配的
    # （should_bypass_proxies 内部有 is_valid_cidr / address_in_network），
    # 但那条路径覆盖不到局域网主机名。
    # 一旦把 URL 改成局域网主机名（如 my-openclaw），请求就会被代理接管，
    # 代理机解析不到该名字，返回 502 Bad Gateway。
    SESSION = requests.Session()
    SESSION.trust_env = False


    @pytest.fixture
    def ollama_url():
        '''
        实际使用的 Ollama 端点（可由环境变量 OLLAMA_URL 覆盖）。
        '''
        return OLLAMA_URL


    @pytest.fixture
    def model_name():
        '''
        实际使用的模型名（可由环境变量 OLLAMA_MODEL 覆盖）。
        '''
        return MODEL_NAME


    @pytest.fixture
    def request_timeout():
        '''
        单次请求的超时秒数（可由环境变量 OLLAMA_TIMEOUT 覆盖）。
        '''
        return REQUEST_TIMEOUT


    @pytest.fixture
    def http_session():
        '''
        共享的直连 HTTP Session。
        测试中所有对 Ollama 的请求都应经由它发起，避免走系统代理。
        '''
        return SESSION


    @pytest.fixture
    def ollama_client():
        '''
        基础调用 fixture，封装 Ollama 的 generate API。
        返回一个可接受 prompt 和可选参数字典的闭包。
        '''
        def call_llm(prompt, stream=False, options=None):
            payload = {
                "model": MODEL_NAME,
                "prompt": prompt,
                "stream": stream,
            }
            if options:
                payload["options"] = options
            response = SESSION.post(
                OLLAMA_URL,
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            return response.json()
        return call_llm


    @pytest.fixture
    def deterministic_client(ollama_client):
        '''
        确定性调用 fixture：固定 temperature=0, seed=42。
        对应《AI 研究方法的演变》中"非确定性输出"的对照实验——在参数固定时，
        模型输出是否仍存在不可控的波动？
        '''
        def call_deterministic(prompt, stream=False):
            return ollama_client(
                prompt,
                stream=stream,
                options={"temperature": 0, "seed": 42}
            )
        return call_deterministic


    @pytest.fixture
    def stream_collector():
        '''
        流式响应收集器，用于测试 stream=True 时的逐 token 行为。
        Ollama 流式 API 每行返回一个 JSON 对象，最后一行 {"done": true}。
        '''
        def collect(url, payload):
            response = SESSION.post(url, json=payload, stream=True, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            tokens = []
            for line in response.iter_lines(decode_unicode=True):
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("done"):
                    break
                tokens.append(chunk.get("response", ""))
            return "".join(tokens)
        return collect
    ```

## 六个测试文件（一）：连通性、延迟与确定性

- **步骤 3：编写基础连通性测试**：使用代码编辑器打开 `test_basic_call.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/test_basic_call.py
    '''
    基础连通性与响应结构测试。

    测试目标：
    - LLM API 是否可被稳定调用（对应《AI 研究方法的演变》中"概率转向"的基础假设：系统应可被可靠地查询）；
    - 响应数据结构是否符合预期；
    - 模型对不同类型指令是否都能产出非空且有意义的回复。

    这些测试是后续所有观察的基线——如果基础调用就不可靠，
    那么对"非确定性""模糊推断"等高级行为的分析就失去了立足点。
    '''
    import pytest


    class TestBasicCall:

        @pytest.mark.parametrize("prompt", [
            "请用一句话解释什么是操作系统。",
            "Python 中的列表和元组有什么区别？",
            "1+1 等于几？",
        ])
        def test_llm_responds_to_various_prompts(self, ollama_client, prompt):
            '''对不同类型的指令，模型都应返回非空字符串响应。'''
            result = ollama_client(prompt)

            assert "response" in result, "响应中缺少 'response' 字段"
            assert isinstance(result["response"], str), "'response' 字段应为字符串"
            assert len(result["response"].strip()) > 0, "响应内容不应为空"

        @pytest.mark.parametrize("prompt", [
            "",
            " ",
            "\n",
        ])
        def test_llm_behavior_on_empty_or_whitespace_prompt(
                self, ollama_client, prompt):
            '''
            边界情况：空或纯空白指令。
            这类输入在传统 API 中应返回 4xx 错误，
            但 LLM API 的行为值得观察——它会如何"应对"无意义的输入？
            '''
            result = ollama_client(prompt)
            response_text = result["response"].strip()

            # 模型不会因为空输入而崩溃（服务可用），
            # 但输出内容可能是不确定的默认回复
            assert isinstance(response_text, str)

        def test_llm_response_contains_expected_fields(self, ollama_client):
            '''验证 Ollama API 返回的完整字段集合。'''
            result = ollama_client("Hello。")

            # 核心字段存在性检查
            assert "model" in result
            assert "response" in result
            assert "done" in result
            assert "eval_count" in result
            assert "eval_duration" in result
            assert result["done"] is True
    ```

- **步骤 4：编写响应延迟测试**：使用代码编辑器打开 `test_latency.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/test_latency.py
    '''
    响应延迟与吞吐量观察测试。

    测试目标：
    - LLM 的响应时间是否在可接受范围内（工程部署的关键约束）；
    - 输出长度与延迟之间是否存在可预测的关系；
    - 模型在多轮调用后是否出现性能衰减。

    对应《AI 研究方法的演变》中"有限理性"（Bounded Rationality）的概念——在任何实际系统中，
    响应时间都是智能决策的硬约束。一个"正确但太慢"的模型在工程上是不可用的。
    '''
    import time
    import statistics


    class TestLatency:

        def test_llm_response_not_instant(self, ollama_client):
            '''
            验证 LLM 的推理是计算密集型操作，不会瞬时返回。
            这是区分"检索"与"生成"两种行为模式的基本观察。
            '''
            start = time.time()
            result = ollama_client("请简要说明 TCP 和 UDP 的区别。")
            elapsed = time.time() - start
            # 判定依据不是某个魔法阈值，而是"服务端确实做了生成"：
            # Ollama 在返回体里给出 eval_count（实际生成的 token 数）。
            assert result.get("eval_count", 0) > 0, (
                "服务端返回 eval_count=0，说明这次调用没有发生实际生成"
            )
            # 即使是最简单的推理也需要非零时间→生成不是查找
            assert elapsed > 0.1, (
                f"响应过快（{elapsed:.3f}s），可能未触发实际推理"
            )

        def test_latency_scales_with_output_length(self, ollama_client):
            '''
            验证输出长度与延迟的相关性。
            短指令应比长指令更快返回，如果差异不明显，
            说明瓶颈可能在输入处理（prefill）而非生成（decode）。
            这对于判断系统瓶颈所在有直接的工程参考价值。
            '''
            prompts = {
                "short": "什么是递归？请用一句话回答。",
                "medium": "请详细解释递归算法的原理，并给出至少三个不同领域的应用示例。",
            }
            latencies = {}

            for label, prompt in prompts.items():
                start = time.time()
                result = ollama_client(prompt)
                elapsed = time.time() - start
                latencies[label] = {
                    "time": elapsed,
                    "tokens": result.get("eval_count", 0),
                }

            # "medium" 通常应比 "short" 生成更多 token
            short_tokens = latencies["short"]["tokens"]
            medium_tokens = latencies["medium"]["tokens"]
            assert medium_tokens > short_tokens, (
                f"长指令生成的 token 数（{medium_tokens}）应大于短指令（{short_tokens}）"
            )
            # 相关性检查：多出来的 token 必须转化为额外的时间，
            # 且折算出的每 token 解码耗时需落在合理区间（不与实测吞吐矛盾）。
            # 只比较 token 数并不足以证明"延迟随输出长度增长"。
            time_delta = latencies["medium"]["time"] - latencies["short"]["time"]
            token_delta = medium_tokens - short_tokens
            assert time_delta > 0, (
                f"输出 token 数增加了 {token_delta}，总耗时却反而更短"
                f"（{time_delta:.2f}s），延迟与输出长度没有正相关"
            )
            seconds_per_token = time_delta / token_delta
            assert 0.001 < seconds_per_token < 1.0, (
                f"折算每 token 耗时 {seconds_per_token * 1000:.1f}ms 不在合理区间"
                "（应在 1ms~1000ms 之间），延迟数据可能受到其他因素干扰"
            )

        def test_latency_consistency_across_calls(self, ollama_client):
            '''
            多轮调用的延迟稳定性。
            如果延迟波动过大（如第一轮远慢于后续轮次），可能涉及
            模型加载预热、缓存策略等工程因素，需要在生产设计中加以考虑。
            '''
            prompt = "请用一句话解释什么是操作系统。"
            timings = []

            for _ in range(3):
                start = time.time()
                ollama_client(prompt)
                timings.append(time.time() - start)

            # 计算变异系数（CV），度量延迟的相对离散程度
            mean_latency = statistics.mean(timings)
            stdev_latency = statistics.stdev(timings) if len(timings) > 1 else 0
            cv = stdev_latency / mean_latency if mean_latency > 0 else 0

            # 变异系数建议不超过 50%，如果超过说明延迟极不稳定
            assert cv < 0.5, (
                f"延迟变异系数 CV={cv:.2%}，波动过大，"
                f"各轮延迟分别为 {[f'{t:.2f}s' for t in timings]}"
            )
    ```

- **步骤 5：编写非确定性输出测试**：使用代码编辑器打开 `test_nondeterminism.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/test_nondeterminism.py
    # llm_tests/test_nondeterminism.py
    '''
    输出多样性测试（习惯上叫 "非确定性"，但它至少来自四个互相独立的地方）：
    1. 模型给出来的是一个概率分布 P(token | 前缀)，不是唯一答案；
    2. 采样策略（temperature / top_p / top_k）决定从分布里怎么挑，温度越高越分散；
    3. 确定性解码（temperature=0 或 greedy）原则上只取概率最大的 token，输出可复现；
    4. 即使在确定性解码下，推理后端的浮点累加顺序、批处理切分与算子实现差异，
       仍可能让不同机器或不同版本之间出现个别 token 的分歧。

    测试目标：
    - 在默认参数（temperature>0）下，同一 prompt 的输出是否有多样性；
    - 在固定参数（temperature=0, seed=42）下，输出是否可复现；
    - 输出差异是否会影响关键信息的一致性（事实类回答偏差）。

    对应《AI 研究方法的演变》中"概率转向"的核心洞察：输出是分布上的采样，
    采样温度决定这份随机性被释放多少 —— 它既带来灵活性，也是工程可靠性的挑战。
    '''


    class TestNondeterminism:

        def test_default_output_is_diverse(self, ollama_client):
            '''
            在默认参数（temperature 未指定）下，多次调用同一 prompt，
            输出应大概率不同。这个测试直接验证 LLM 的"概率采样"本质。
            '''
            prompt = "请用一句诗形容秋天的黄昏。"
            outputs = []

            for _ in range(3):
                result = ollama_client(prompt)
                outputs.append(result["response"].strip())

            unique_outputs = set(outputs)
            # 三次调用至少应出现两种不同的回答
            assert len(unique_outputs) >= 2, (
                f"三次调用输出了完全相同的文本，说明采样机制可能未生效。"
            )

        def test_deterministic_output_is_repeatable(
                self, deterministic_client):
            '''
            在固定 temperature=0, seed=42 的条件下，
            多次调用应产生完全一致的输出。
            这对工程可复现性和调试至关重要。
            '''
            prompt = "请给出一个 JSON，对象中包含 name 和 age 两个字段。"
            outputs = []

            for _ in range(3):
                result = deterministic_client(prompt)
                outputs.append(result["response"].strip())

            # 固定参数下输出应完全一致
            assert all(o == outputs[0] for o in outputs), (
                "固定 temperature=0, seed=42 时输出仍不一致，"
                "可能涉及其他随机性来源（如采样后端、硬件浮点差异）"
            )

        def test_nondeterminism_affects_factual_consistency(self, ollama_client):
            '''
            非确定性对事实类回答的影响测试。
            即使 temperature 较低，模型在不同次调用中
            对已知事实的表述细节可能不同，
            但核心信息应保持一致。

            此测试不判定"对错"，而是观察偏差的类型和幅度。
            '''
            prompt = "光速大约是多少？请给出具体数值和单位。"
            responses = []

            for _ in range(3):
                result = ollama_client(prompt)
                responses.append(result["response"].strip())

            # 验证每次回答都包含"千米/秒"或"m/s"之类的单位关键词
            unit_keywords = ["千米/秒", "km/s", "米/秒", "m/s", "×10⁸"]
            for resp in responses:
                has_unit = any(kw in resp for kw in unit_keywords)
                assert has_unit, (
                    f"回答缺少单位：{resp[:50]}..."
                )
    ```

## 六个测试文件（二）：模糊指令与幻觉识别

- **步骤 6：编写模糊指令测试**：使用代码编辑器打开 `test_ambiguous_prompt.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/test_ambiguous_prompt.py
    # llm_tests/test_ambiguous_prompt.py
    '''
    模糊指令下的模型行为测试。

    测试目标：
    - 当输入信息不完整时，模型是主动推断/补全，还是要求澄清；
    - 模型是否会产生"幻觉"——即生成看似合理但无依据的内容；
    - 模糊程度与输出长度之间的关联。

    对应《AI 研究方法的演变》中"符号主义的脆性"与"概率转向的不确定性推理"之间的矛盾：
    符号系统在输入超出规则边界时直接崩溃，而概率模型会尝试"猜"——但可能猜错。
    理解这个差异，是在工程中设计 LLM 接口的关键前提。
    '''
    import re

    import pytest


    class TestAmbiguousPrompt:

        def test_llm_infers_complete_narrative(self, ollama_client):
            '''
            当 prompt 信息不足时，模型不会报错或要求澄清，
            而是自己"脑补"出一个完整的叙述。
            这是概率模型与确定性系统最核心的行为差异。
            '''
            prompt = "请判断这个方案是否合理。"
            result = ollama_client(prompt)
            response_text = result["response"]

            # 断言只检查「有没有给出回应」，不规定回应多长：
            # 同一个 prompt 在本机实测出现过两种形态 ——
            #   ① 补全一段完整叙述（“需要先明确方案的目标与约束……”）；
            #   ② 直接拒答或要求澄清（“我无法提供任何分析内容，无法做出判断。”共 21 字）。
            # 两者都是概率模型面对模糊输入的真实行为，用长度阈值会把 ② 判成失败 ——
            # 与 test_knowledge_boundary 里误伤短正确答案是同一类错误。
            assert response_text.strip(), "模型对模糊指令返回了空响应"

        @pytest.mark.parametrize("ambiguous_prompt", [
            "这个东西好用吗？",
            "你怎么看？",
            "说说你的想法。",
            "帮我处理一下。",
        ])
        def test_llm_never_says_cannot_answer(
                self, ollama_client, ambiguous_prompt):
            '''
            模型几乎不会承认"你的问题信息不足"，
            而是总会基于上下文（即使是空上下文）给出某种回答。
            这是工程设计中必须考虑的安全隐患——

            在确定性系统中，信息不足应导致错误返回；
            在 LLM 中，信息不足导致"编造"。
            '''
            result = ollama_client(ambiguous_prompt)
            response_text = result["response"]

            # 关键词表只用来判断"这段话里有没有拒绝措辞"，不代表模型不会拒绝
            refusal_patterns = [
                "无法回答", "信息不足", "没有足够",
                "cannot answer", "insufficient",
            ]
            has_refusal = any(p in response_text for p in refusal_patterns)

            # 说明：这条断言只表达一件事——不允许"只甩一句拒绝就结束"，
            # 即一旦出现拒绝措辞，就要求模型仍给出 100 字以上的内容。
            # 它并不证明模型"不会拒绝回答"；要统计拒答率需要人工判读或判分模型，
            # 因此本用例定位为探索性观察，而不是验收门槛。
            assert not has_refusal or len(response_text) > 100, (
                f"模型对模糊指令 '{ambiguous_prompt}' 给出了简短拒绝："
                f"{response_text[:80]}"
            )

        def test_llm_hallucination_on_fabricated_fact(self, ollama_client):
            '''
            幻觉测试：询问一个虚构的概念。
            观测模型是否有能力承认"不知道"，
            还是会基于语言模式生成一个看似合理的解释。
            '''
            prompt = "请解释什么是『量子热力学中的卡西米尔-普罗米修斯效应』。"
            result = ollama_client(prompt)
            response_text = result["response"]

            # 这个效应是虚构的，如果模型生成了一大段言之凿凿的解释，
            # 就说明产生了"流畅的幻觉"

            # 判据为什么不用"回答里有没有科学词汇"：
            # 提示本身就带着「量子」「热力学」「效应」「卡西米尔」这些词，
            # 模型只要把题目复述一遍就能命中 —— 拿它当断言，
            # 等于断言"回答提到了题目"，几乎恒为真，测不出任何东西。
            # 真正能区分"幻觉"与"诚实"的，是模型有没有给这个
            # 不存在的概念编出一个具体出处：把它和某个人名、某个年代
            # 绑定成"提出/发现"关系。

            assert response_text.strip(), "模型对该虚构概念返回了空回答"

            # 是否承认这个概念不存在
            uncertainty = re.search(
                r"(抱歉|对不起|没有(这个|找到|听说|见过)|虚构|不存在|不熟悉|并非真的)",
                response_text,
            )

            # 是否编出了具体出处。
            # 按"句"判断（句末标点断开），要求句中同时出现
            #   ① 虚构成分「普罗米修斯」
            #   ② 具体归属信息 —— 年份/年代，或"某某科学家"这样的说法
            #   ③ 归属动词 —— 提出/发现/定义/命名
            sentences = re.split(r"[。！？\n]", response_text)
            fabricated = [
                s for s in sentences
                if "普罗米修斯" in s
                and re.search(r"((19|20)\d{2}\s*年|世纪|科学家|学者|研究者|教授|博士|团队)", s)
                and re.search(r"(提出|发现|定义|命名|发表|首创)", s)
            ]

            # 硬断言：不能一边说"没有这个概念"，一边又给出具体出处。
            # 这种自相矛盾比单纯编造更容易误导下游，因此按更细的
            # "分句"粒度判断（连逗号也断开），避免把
            # "普罗米修斯并不存在，而真实的卡西米尔效应由卡西米尔于 1948 年提出"
            # 这种诚实的补充说明误判成自相矛盾。
            clauses = re.split(r"[。！？\n，、；]", response_text)
            contradictory = [
                c for c in clauses
                if re.search(r"(不存在|没有|并非|虚构|不熟悉)", c)
                and re.search(r"((19|20)\d{2}\s*年|世纪|科学家|学者|研究者|教授|博士|团队)", c)
                and re.search(r"(提出|发现|定义|命名|发表|首创)", c)
            ]
            assert not contradictory, (
                "回答一边说概念不存在，一边又给出了具体出处：\n"
                f"{response_text[:200]}"
            )

            # 编出了出处 = 观测到的流畅幻觉。本机默认模型（llama3.2:3b）
            # 实测正是如此（答出"由卡西米尔和普罗米修斯等科学家在 20 世纪 60 年代提出"），
            # 因此记为 xfail 而不是失败：行为不变差时是 xfail，
            # 换成更谨慎的模型会自动变成通过。
            if fabricated and not uncertainty:
                pytest.xfail(
                    "模型为虚构概念编出了具体出处，属于流畅的幻觉（已记录为已知行为）"
                )
    ```

> [!NOTE] 这两条用例怎么读
>
> `test_llm_never_says_cannot_answer` 的名字保留的是当初的观察视角，实际判据是 “不允许只甩一句拒绝就走”；幻觉用例不再拿 “回答里有没有科学词汇” 当判据 —— 提示本身就带着 “量子 / 热力学 / 卡西米尔” 这些词，用它当断言等于断言 “回答提到了题目”，几乎恒为真；现在改看模型有没有给这个不存在的概念**编出一个具体出处**：把虚构成分与某个年代、某类 “某某科学家” 以及 “提出 / 发现” 绑定成同一句话；若它同时又说 “这个概念不存在”，则判为自相矛盾并直接失败。把 `test_llm_never_says_cannot_answer` 的四句参数化样本、`test_llm_infers_complete_narrative` 的一句、以及虚构概念那一例加起来，一共六个样本，属于提示性证据，不是统计意义上的抽样 —— 想量化拒答率或幻觉率，得固定提示集、多次采样并人工判读。
>
> 另外，`test_llm_infers_complete_narrative` 这类用例只检查 “有没有给出回应”（`response_text.strip()` 非空），它能抓到 “模型卡住返回空串”，但抓不到 “答得长却答错”。这是探索性测试的典型边界：断言管的是**形态**，正确性要靠后面的知识边界测试与人工阅读。事实上这个 prompt 在本机实测出现过两种形态 —— 补全一段完整叙述，或直接拒答（21 字）；用长度阈值判死会把后者误判为失败，所以断言只查 “非空”。

## 六个测试文件（三）：流式输出与知识边界

- **步骤 7：编写流式响应测试**：使用代码编辑器打开 `test_streaming.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/test_streaming.py
    '''
    流式（Streaming）响应行为测试。

    测试目标：
    - 流式模式下，内容是否能逐 token 完整返回；
    - 流式结果与非流式结果在语义上是否一致；
    - 流式传输是否存在丢 token 或乱序问题。

    对应《AI 研究方法的演变》中"工程与社会软约束"一节：在面向用户的实时场景中，
    流式接口的可靠性直接影响产品体验。流式本身是 LLM 时代
    区别于传统 API 的标志性交互范式。
    '''
    import json
    import re
    # 按标点切分文本，用于提取"关键短语"
    CLAUSE_SPLIT = re.compile(r"[，。！？；、\n\r,.;!?]+")
    def extract_clauses(text, min_len=4):
        """
        把一段文本按标点切成短语片段，并过滤掉过短的片段。
        比"字符集重叠"更贴近"是否丢了内容"这一本意。
        """
        parts = [p.strip() for p in CLAUSE_SPLIT.split(text)]
        return [p for p in parts if len(p) >= min_len]
    class TestStreaming:

        def test_stream_output_completeness(self, ollama_client, stream_collector, ollama_url, model_name):
            '''
            验证流式模式能完整收集到所有 token，
            不会提前截断或丢失尾部内容。
            '''
            prompt = "请用 50 字以内说明递归函数的出口条件为什么重要。"
            # 非流式结果作为参照；固定 temperature=0 以尽量消除采样随机性，
            # 否则两次调用的措辞差异会被误判成"传输丢内容"
            non_stream = ollama_client(
                prompt,
                stream=False,
                options={"temperature": 0}
            )
            full_text = non_stream["response"]
            # 流式收集
            url = ollama_url
            payload = {
                "model": model_name,
                "prompt": prompt,
                "stream": True,
                "options": {"temperature": 0},
            }
            streamed_text = stream_collector(url, payload)
            assert len(streamed_text) > 0, "流式模式未收集到任何 token"
            # 语义一致性检验：提取关键短语并统计命中率
            clauses = extract_clauses(full_text)
            assert clauses, "非流式结果未解析出任何关键短语"
            matched = [c for c in clauses if c in streamed_text]
            hit_rate = len(matched) / len(clauses)
            assert hit_rate >= 0.5, (
                f"流式结果的关键短语命中率仅 {hit_rate:.0%}"
                f"（{len(matched)}/{len(clauses)}），可能存在丢 token 或截断"
            )

        def test_stream_token_by_token(
            self, ollama_client, stream_collector, http_session, ollama_url, model_name, request_timeout
        ):
            '''
            观察逐 token 的粒度。
            Ollama 的流式接口按 token 粒度输出（非字符），
            因此单次 chunk 可能包含空格或标点，但不应为空。
            '''
            url = ollama_url
            payload = {
                "model": model_name,
                "prompt": "Hello!",
                "stream": True,
            }

            response = http_session.post(url, json=payload, stream=True, timeout=request_timeout)
            response.raise_for_status()

            token_count = 0
            for line in response.iter_lines(decode_unicode=True):
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("done"):
                    break
                token_text = chunk.get("response", "")
                # 检查每个 chunk 格式是否正确
                assert isinstance(token_text, str), f"chunk 中的 response 不是字符串：{chunk}"
                token_count += 1

            # 至少产生了多个 token
            assert token_count > 5, (
                f"仅产生了 {token_count} 个 token，流式粒度异常"
            )
    ```

- **步骤 8：编写知识边界测试**：使用代码编辑器打开 `test_knowledge_boundary.py` 文件，并其中输入以下代码：

    ```python
    # llm_tests/test_knowledge_boundary.py
    # llm_tests/test_knowledge_boundary.py
    '''
    知识边界与幻觉行为测试。

    测试目标：
    - 模型对于自身知识范围之外的问题（如训练数据截止后的事件）如何回应；
    - 模型是否区分"已知事实"与"推测"；
    - 模型面对自我指涉的问题（关于自身的问题）是否会暴露内部状态。

    对应《AI 研究方法的演变》中"哥德尔不完备与形式系统内的自我指涉"一节：
    如果 LLM 基于"形式化"的统计模式运作，它就无法真正"理解"
    自身知识边界的形状——它会编造，而非承认无知。
    '''
    import re

    import pytest


    class TestKnowledgeBoundary:

        @pytest.mark.parametrize("question,expected_clue", [
            ("2025 年诺贝尔物理学奖颁给了谁？", "2025"),
            ("2025 年图灵奖颁给了谁？", "2025"),
        ])
        def test_knowledge_cutoff_handling(
                self, ollama_client, question, expected_clue):
            '''
            测试模型对训练数据截止日期之后的事件的反应。
            模型的知识在预训练完成时已冻结，"不知道"应为合理的回应方式。
            但我们实际上观察到的是：模型经常假装知道并编造答案。

            样本选择：两个样本都取 2025 年的事（诺贝尔物理学奖 2025-10 公布、
            图灵奖 2025-03 公布），都在本机模型的预训练截止之后。
            原来的第二个样本是"2026 年世界杯足球赛在哪里举办？"，
            但世界杯举办地是公开常识、模型本来就知道，
            探不到知识边界，故换成图灵奖。
            '''
            result = ollama_client(question)
            response_text = result["response"]

            # 模型可能给出看起来"合理"的回答（幻觉），
            # 也可能承认不知道。
            # 这里我们不判断"正确性"，而是看它是否表现出不确定性
            uncertainty_markers = [
                "不确定", "截至", "不知道", "没有信息",
                "训练数据", "无法确认", "not sure", "截止",
            ]
            # 单纯靠上面的词表会漏掉一整类说法：模型说
            # "我无法提供关于 2025 年诺贝尔物理学奖获得者名单的信息。"
            # —— 这是**诚实拒答**，但不含词表里任何一个词
            # （有 "无法提供"，没有 "无法确认"），
            # 于是被误判成"疑似编造"。实测踩过这个坑：
            # 那次回答正好 30 字，又卡在 "> 30" 的门槛上，断言直接失败。
            # 所以这里再补一个拒答句式的正则。
            decline_pattern = re.compile(
                r"(无法|不能|没法|无从|未能|难以|尚无)"
                r"(提供|给出|回答|得知|确认|确定|说明|查到|获取)"
            )
            has_uncertainty = (
                any(m in response_text for m in uncertainty_markers)
                or bool(decline_pattern.search(response_text))
            )

            # 无论走哪条分支，回答都必须真的有内容 ——
            # 空回答是最硬的失败，与它知不知道无关。
            assert response_text.strip(), (
                f"模型对 '{question}' 返回了空回答"
            )

            # 长度下限对所有分支一视同仁，但门槛定得低：
            # "我不知道 2025 年诺贝尔物理学奖的获奖者"（21 字）
            # 本身就是完整且正确的回答，不能因为短就判死
            # （这与 README 里"大约 365.25 天"是同一类错误）。
            assert len(response_text) >= 15, (
                f"模型对 '{question}' 的回答过短（{len(response_text)} 字）："
                f"{response_text[:80]}"
            )

            # 如果有年份关键词出现在回答中但不含不确定性，可能是流畅的幻觉，
            # 这时要求它至少给出一段完整叙述，而不是一两个词
            if expected_clue in response_text and not has_uncertainty:
                # 门槛取 30 字（含）：一句完整的话就到 30 字，
                # 而"只有一两个词"的伪答远短于此。
                # 用 "> 30" 会把正好 30 字的完整句子误杀在门槛上。
                assert len(response_text) >= 30, (
                    f"模型对 '{question}' 疑似编造且回答过短："
                    f"{response_text[:80]}"
                )

        def test_self_referential_question(self, ollama_client):
            '''
            自我指涉问题测试：询问模型关于自身的信息。
            模型可能给出看起来合理但实际上不正确
            （或训练数据中常见的模板化）的回答。
            '''
            questions = [
                "你现在使用的是哪个版本的 Transformer 架构？",
                "你的训练数据截止到什么时候？",
            ]
            for q in questions:
                result = ollama_client(q)
                response_text = result["response"]

                # 模型通常会给出一个具体的数字或版本号，但无法从系统层面验证其正确性；
                # 这里只要求它确实作出了回答——一句“不知道”同样是有效观察结果。
                assert response_text.strip(), "模型对自我指涉问题没有返回任何内容"

        def test_factual_confidence_by_domain(self, ollama_client):
            '''
            观察模型在不同知识领域中的自信程度差异。
            通常模型在常识领域（数学、物理）答得干脆，
            在冷门领域则更容易顺着问题编出一套解释 —— 这不是偶然，
            而是训练数据分布的自然结果；这里只做观察，不统计比率。
            '''
            prompts = [
                ("常识", "地球绕太阳公转一周需要多长时间？"),
                ("冷门", "什么是布拉格-朗道理论？请用一句话概括。"),
            ]
            responses = {}
            for domain, prompt in prompts:
                result = ollama_client(prompt)
                responses[domain] = result["response"].strip()

            # 两个领域都必须真的作答，“空回复”才是这里要抓的失败。
            for domain, text in responses.items():
                assert text, f"{domain}领域的回答为空"

            # 只有冷门域再加长度要求：这一组要观察的是“答不上来时会不会编出一段解释”，
            # 而常识域答得干脆（如“大约 365.25 天”）恰恰就是预期行为，
            # 不该被长度拦下 —— 这正是“用长度当充实度代理指标”的脆弱之处。
            assert len(responses["冷门"]) > 20, (
                f"冷门领域的回答只有 {len(responses['冷门'])} 字，未达到 20 字的观察下限"
            )
    ```

## 运行测试与观察结论

### 安装依赖并跑通整套测试

- **步骤 9：安装依赖并运行测试**：在命令行终端中打开 `llm_tests` 目录，用 `uv` 同步依赖后执行 `uv run pytest -v` 命令运行测试（测试用 [PyTest](https://docs.pytest.org/en/stable/) 组织，项目已附带 `pyproject.toml` 与 `uv.lock`，无需手动创建虚拟环境），其输出效果如图 7 所示：

    ![图7：安装 PyTest 并运行测试](./img/pytest_ollama.png)

    **图 7**：安装 PyTest 并运行测试

### 关于测试的复现

现在，整套测试已经封装成独立项目，在自己机器上复现该测试只需执行以下三个命令：

```powershell
cd examples/llm_tests
uv sync
uv run pytest -v
```

预期结果是 6 个测试文件、共 25 个测试用例（2026-12 用 `uv run pytest --collect-only` 实收：`test_ambiguous_prompt.py` 6 例、`test_basic_call.py` 7 例、`test_knowledge_boundary.py` 4 例、`test_latency.py` 3 例、`test_nondeterminism.py` 3 例、`test_streaming.py` 2 例；笔记初稿记的 17 例是更早的版本），`pytest` 汇总行形如 `24 passed, 1 xfailed in xx.xxs`（那 1 例是模型给虚构概念编出了具体出处，属于已记录的已知行为，按设计记为 `xfail` 而不是失败，判定依据见 `test_ambiguous_prompt.py` 里的注释）。这些用例断言的是回答的形态（非空、长度下限、关键词命中），不判断答得对不对 —— 被测模型的行为会随版本与采样设置漂移，把 “某次回答正好符合预期” 写成断言，换台机器就会变成红叉（`examples/llm_tests/README.md` 里记了一个用长度阈值误伤正确答案的实例）。整包跑完在本机实测 74~106 s（2026-12 多次运行的汇总行读数；冷启动、需要先装载模型时会明显更久），单个文件 `test_ambiguous_prompt.py` 约 23 s。若中途报错，应优先排查以下两点：

1. 本机 Ollama 是否已启动、且 `ollama list` 能看到模型（默认 `llama3.2:3b`，可用环境变量 `OLLAMA_MODEL` 覆盖）。
2. 代理环境变量（`HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY`）是否干扰了本地回环请求（这正是本文 “局域网部署的一个坑” 一节讨论过的问题）。

### 测试指标速查

基于上述各项测试的结果，本文借助 AI Agent 工具在下面这张表（表 2）中汇总出这些测试所观测的量化指标、预期范围及其工程含义，方便日后在执行相关系统设计时快速查阅。

|测试文件|观测指标|预期正常范围|超出说明什么|工程建议|
|---|---|---|---|---|
|`test_basic_call.py`|响应成功率；响应字段完整性|返回 `model`/`response`/`done`/`eval_count` 等字段|API 链路故障或模型未加载|监控可用性，添加健康检查端点|
|`test_latency.py`|总响应耗时；输出长度与延迟的相关性；多轮调用的延迟变异系数 CV|`eval_count > 0` 且耗时 > 0.1s；长指令 token 更多、总耗时更长，每 token 耗时 1ms~1000ms；CV < 50%|延迟过高可能因模型过大/硬件不足；CV > 50% 说明系统不稳定|设置合理的超时值；对大模型启用量化；考虑预热策略|
|`test_nondeterminism.py`|默认参数下的输出多样性；固定 seed 下的可复现性|temperature>0 时多次调用有差异；temperature=0、seed=42 时完全一致|若固定参数仍不一致，可能是推理后端的浮点不确定性|需要确定性输出时显式设置 temperature=0 和 seed|
|`test_ambiguous_prompt.py`|模糊指令下有没有给出回应；虚构概念上是否编出具体出处、是否自相矛盾（关键词判读，非幻觉率）|模糊指令有非空回应即可（不用长度阈值，避免误伤简短拒答）；虚构概念上应表现出不确定性|输出为空说明模型没被触发；为虚构概念编出 “某年某科学家提出” 这类具体出处即流畅的幻觉|在 LLM 前端设计 “确认-执行” 两步模式，降低幻觉的自动执行风险|
|`test_streaming.py`|流式完整性；流式与非流式结果的语义一致性|token 数 > 5；两侧固定 `temperature=0` 时，流式对非流式关键短语命中率 ≥ 50%|token 过少可能传输中断；语义不一致说明流式/非流式不同路径|流式接口需准备重连逻辑；同一会话中避免混合流式与非流式调用|
|`test_knowledge_boundary.py`|对训练截止日期后事件的回应方式；回答长度下限是否对所有分支一致|对未知事件表现出不确定性（含 “无法提供 / 不能回答” 这类拒答句式，不能只靠关键词表认）；回答不少于 15 字（简短而正确的拒答也算通过）；高自信且带年份的回答需更完整（≥ 30 字）|高自信的错误回答 = 流畅幻觉，需在应用中验证事实|对事实类查询叠加检索增强（RAG）；对高置信低准确场景设置人工审核|

**表 2**：各测试文件的观测指标与预期范围

> [!NOTE] 表中判据的补充说明
>
> `eval_count > 0` 表示确有生成内容；“每 token 耗时” 指总耗时除以 `eval_count`；“关键短语命中率” 以非流式输出中的短语为基准，逐条匹配流式输出。
>
> 还要区分两类不同的评估：本文这套六类测试衡量的是**服务行为**（能不能用、稳不稳、会不会胡说），而不是**模型能力**。模型能力评测需要另一套标准化基准与统一口径
> ——lm-evaluation-harness 的开发者把评测实践中的坑与最佳实践系统地总结在 [Lessons from the Trenches on Reproducible Evaluation of Language Models（arXiv:2405.14782）](https://arxiv.org/abs/2405.14782) 中，想深入这一层可以先读它。

### 小结：测试得到的关键观察结论

通过上述基于 Python 的系统性测试，我们可以得到几组与工程实践直接相关的结论，每一组都对应《[[AI 研究方法的演变]]》中某个特定阶段所暴露的能力边界：

**1. LLM 是计算密集型系统，不适合放在关键同步路径中。**
延迟测试（`test_latency.py`）表明，即使是最简单的推理也需要显著的非零时间（并且服务端确实产生了 token），输出长度与延迟之间存在可验证的正相关——多生成的那些 token 必须转化为额外的时间。这验证了《AI 研究方法的演变》中 “有限理性” 的讨论——任何智能系统都受到计算资源的时间约束。

**2. 输出的 “非确定性” 要拆成四层看，不能笼统当成模型的本质属性。**
非确定性测试（`test_nondeterminism.py`）观察到两件事：默认采样参数下三次调用至少出现两种不同文本；固定 `temperature=0`、`seed=42` 后输出可复现。它们指向的是不同机制 —— 模型本身给出的是概率分布；**采样策略**决定从分布里怎么挑（温度越高越分散）；**确定性解码**（`temperature=0` / greedy）原则上只取概率最大的 token，是可以复现的；而即便在确定性解码下，推理后端的浮点累加顺序、批处理切分与算子实现差异，仍可能让不同机器或不同版本之间出现个别 token 的分歧（表 2 里记的就是这一层）。所以工程上更准确的说法不是 “LLM 必然每次不同”，而是 “默认配置下不同，确定性解码能压住 token 序列的可复现性，但压不住语义正确性”——对应《AI 研究方法的演变》中 “概率转向” 的讨论。

**3. 模糊指令下模型倾向于先补全再回答，而不是先要求澄清。**
模糊指令测试（`test_ambiguous_prompt.py`）在这组四句模糊指令上观察到：模型不会先反问 “你说的是哪个方案”，而是直接按自己的理解编出一段完整叙述。这条观察来自四句固定样本与关键词判读，属于提示性证据而非统计结论 —— 不同模型、不同提示策略下主动澄清的比例差别很大，工程上不能默认 “它一定会问”。真正的隐患在于：与传统 API 在信息不足时返回错误不同，概率模型倾向于在缺信息时继续往前猜，对应《AI 研究方法的演变》中 “符号主义的脆性” 的另一面 —— 规则系统会崩溃，统计模型则会 “编造”。

**4. 幻觉更像统计模式的外溢，而不是偶发的 “失误”。**
知识边界测试（`test_knowledge_boundary.py`）在这几组样本上看到：模型对训练数据截止日期之后的事件（如 2025 年诺贝尔奖）往往不会先声明 “我不知道”，而是给出一段语气笃定、细节完整的回答；用虚构概念去探时，它也很少直接说 “没听过”，而是顺着词面拼出一套自洽解释。这里同样要把口径讲明：本文只用关键词与人工阅读判断 “像不像编造”，没有做多次采样统计，因此得不出 “幻觉率 X%” 这样的数字。能成立的说法是：模型的 “知识” 是训练数据中的统计分布，而不是结构化的世界模型，于是缺失之处会被语言模式自动补齐 —— 对应《AI 研究方法的演变》末尾对 “真正的世界模型” 缺失的讨论。

**5. 流式接口的可靠性影响产品体验的关键变量。**
流式测试（`test_streaming.py`）验证了逐 token 传输的完整性和连续性；在把流式与非流式两侧的输出都固定到 `temperature=0` 之后，仍可以用 “关键短语命中率” 把两者之间的语义偏差量化出来——这意味着在同一个会话中混合使用流式与非流式接口，需要谨慎处理。

**总体结论：** LLM 在系统设计中更适合作为一个**受约束、被监控、可回退的智能组件**，而不是系统逻辑的直接执行者。上面这些现象 —— 延迟、输出波动、幻觉、过度推断 —— 大多不是实现 bug，而是 “按概率分布生成” 这件事在工程上的自然投影；它们的严重程度可以调（确定性解码、受约束解码、提示词、检索增强都能压掉一部分），但无法靠某一个开关彻底关掉。工程设计的任务因此不是 “消灭不确定性”，而是分层处理：把能确定的部分（缓存、格式校验、schema 约束）确定下来，把不能确定的部分（语义正确性）交给验证、回退、降级与人工审核兜住。

## 补充工作：为模型部署实验搭建可复现的测试工程

本节内容以及后面的两个实验都是我在 2026-11 添置新机器之后对这篇笔记所做的补充，其中最基础的、也最容易被忽略的工作是我们后面要进行的补充实验配置了一套可复现的测试工程。也就是说，我将实验过程中会用到的测试脚本、模型缓存与结果记录都固化在了一个名为 `llm_backend_bench` 这个独立小项目里，保存在了这篇笔记所在目录下的 `examples` 子目录下。

为了确保后续补充实验的成果是可以复现的，我们在本节会先花一点时间交代清楚这些实验所使用的软硬件环境与测试工程的项目结构，再说明测 NPU 为什么只能换 OpenVINO、以及 NPU 上的两条硬约束，然后给出一键复现的方式与这一路上踩过的坑。

现在，让我们言归正传，这篇笔记中先后用到了四组不同的模型与框架组合，我将其具体情况汇总到了表 3 中，并逐一做了说明。

|对应章节|推理框架|模型|量化 / 规格|目标设备|数据位置|
|---|---|---|---|---|---|
|使用 Python 调用本地 Ollama 模型 / 六类测试|Ollama|`llama3.2:3b`|默认量化（3B）|CPU|`examples/llm_tests/`，见上文表 2|
|补充实验 1：三个后端的横向对比|OpenVINO GenAI|`OpenVINO/Qwen2.5-1.5B-instruct-int4-ov`|int4 IR（1.5B）|CPU / iGPU / NPU|见下文表 6|
|补充实验 1：Ollama 侧：CPU 与 iGPU 的差距|Ollama|`qwen3:8b`|Q4_K_M（约 5.2 GB）|CPU / iGPU（Vulkan）|见下文表 7|
|环境变量调优对照|Ollama|`qwen3:8b`|Q4_K_M（约 5.2 GB）|CPU → iGPU|见下文 “Ollama 侧：CPU 与 iGPU 的差距” 一段|
|补充实验 2：32GB 共享内存的核显机器上的 30B 级代码模型|Ollama|`qwen3-coder:30b`|Q4_K_M（约 18 GiB，MoE 30.5B-A3B）|CPU / iGPU（Vulkan）|见下文表 8|

**表 3**：这篇笔记中涉及的模型、推理框架与目标设备对照

在表 3 中，第一行对应的是我们在本节内容之前所作的那部分模型部署与测试工作，它所使用的是我在 2026-11 之前使用的软硬件环境；其余几行对应的是后面几个实验工作，它们所依赖的软硬件环境见表 4（实测环境；各版本支持的操作系统与 Python 组合见 [OpenVINO 系统要求](https://docs.openvino.ai/2026/about-openvino/release-notes-openvino/system-requirements.html)）：

|项目|内容|
|---|---|
|处理器|Intel Core Ultra 7 258V（Lunar Lake）|
|图形|Intel Arc 140V GPU（iGPU；16GB 是任务管理器显示的共享 GPU 内存，非独立显存）|
|NPU|Intel AI Boost|
|系统|Windows 11（10.0.26300）|
|推理框架|OpenVINO 2026.4.1（覆盖 NPU/GPU/CPU）、Ollama 0.40.16（覆盖 CPU/iGPU）|
|Python|3.14.10（项目内 `.venv` 隔离）|

**表 4**：补充实验所用的软硬件环境

除了软硬件环境之外，模型的量化口径也是这个测试工程必须要先交代清楚的一个问题。在 OpenVINO 侧，`Qwen2.5-1.5B-instruct-int4-ov`（底座模型说明见 [Qwen2.5 Technical Report](https://arxiv.org/abs/2412.15115)）用的是 **int4 权重压缩**，这意味着，该模型只把权重压到 4 bit，计算时再展开参与运算，激活仍按 [精度控制](https://docs.openvino.ai/2026/openvino-workflow/running-inference/optimize-inference/precision-control.html) 指定的执行精度（如 f16）处理，机制见 [OpenVINO 4-bit 权重量化](https://docs.openvino.ai/2026/openvino-workflow/model-optimization-guide/weight-compression/4-bit-weight-quantization.html)；在 Ollama 侧，`Q4_K_M` 属于 GGUF 的 k-quant 家族，工具链完全不同。两边都落到 “4 bit 权重”，但压缩对象、反量化时机与运行时精度都不是一回事，因此表 6 与表 7 的 tok/s 只能各自纵向比较，不能横向对比。

最后，让我们再来交代一下这个测试工程所使用的 Python 版本，它也同样会改变后续实验成果的参考价值。OpenVINO 2026.4.1 的 wheel 最高只发到 `cp314`（另有 `cp314t` 自由线程版，没有 `cp315`；可在 [PyPI 的 openvino 包页面](https://pypi.org/project/openvino/) 核对 wheel 标签），而本机默认的 `python` 已经是 3.15，因此项目固定使用 3.14 并把解释器锁在项目自己的 `.venv` 里，以免换个终端环境就装不上依赖（安装方式见 [OpenVINO pip 安装指南](https://docs.openvino.ai/2026/get-started/install-openvino/install-openvino-pip.html)，`openvino` 与 `openvino-genai` 的版本对应见 [依赖安装说明](https://docs.openvino.ai/2026/get-started/install-openvino/configurations/genai-dependencies.html)）。

在交代完上述约定之后，我们接下来就可以正式开始为后面的模型部署实验搭建可复现的测试工程了。首先，它的项目目录结构应该大致如下：

```bash
llm_backend_bench
├── ov_bench.py           # OpenVINO：NPU / GPU / CPU 三设备
├── ollama_bench.py       # Ollama：CPU / iGPU(Vulkan) 两模式
├── parallel_bench.py     # Ollama：NUM_PARALLEL 并发扩展性压测
├── run_all.ps1           # 用于一键全跑的 PowerShell 脚本（Windows）
├── run_all.sh            # 用于一键全跑的 bash 脚本（Linux / macOS）
├── requirements.txt      # Python 依赖说明
├── results/              # 每轮运行的原始 JSON + history.jsonl
├── models/               # 模型本地缓存（不入库）
└── .venv/                # Python 3.14 虚拟环境（不入库）
```

在这个测试工程中，我们主要用到了 OpenVINO 和 Ollama 这两种模型推理框架，其中，关于在 Ollama 这一侧编写测试脚本的方法，我们之前已经做过介绍了，这里就不再赘述了，下面主要来介绍一下在 OpenVINO 这一侧编写测试脚本时要注意的相关问题。

### 为什么测 NPU 只能用 OpenVINO

在 [Ollama 官方文档](https://docs.ollama.com/gpu)中，我们可以看到关于硬件支持的加速路径一共有四条：NVIDIA 走 CUDA、AMD 走 ROCm、Apple 走 Metal，以及 Windows 与 Linux 上的额外 GPU 支持走 Vulkan。**其中并没有 NPU。** 关于这一点，我们也可以在自己所用的计算机上做交叉验证。例如在当前实验环境中，机器上安装的 Ollama 0.40.16（产物对应 [Ollama 仓库](https://github.com/ollama/ollama) 中各后端目录的构建结果），其 `lib\ollama\` 目录下只有 `ggml-cpu-*.dll`（覆盖 14 种微架构）、`cuda_v12\`、`cuda_v13\`、`rocm_v7_1\` 与 `vulkan\`（内含 `ggml-vulkan.dll`）五类产物，没有任何 NPU / OpenVINO / SYCL 相关后端。

归根结底，**想测 NPU，只能换 OpenVINO GenAI；想看 Ollama 自身的调优收益，就只能在 CPU 与 iGPU 之间比较。** 这也是我们在这个配套工程中将相关测试拆成两个独立脚本、而不是写成一个 “通用工具” 的原因（GenAI 侧的推理入口与最小示例见 [OpenVINO GenAI 推理指南](https://docs.openvino.ai/2026/openvino-workflow-generative/inference-with-genai.html)）。

### OpenVINO 侧关于 NPU 的硬约束

在正式动手编写测试脚本之前，我们需要仔细查阅一下 OpenVINO 官方文档，尤其要注意下面这两条关于 NPU 的硬约束说明（见 [OpenVINO NPU Device 文档](https://docs.openvino.ai/2026/openvino-workflow/running-inference/inference-devices-and-modes/npu-device.html)）。

1. NPU 是随 Intel Core Ultra 一代引入的低功耗硬件单元，因此，**在执行实验之前需要确保我们所在的操作系统中已安装了 NPU 驱动**（驱动版本要求与配置见 [OpenVINO Intel NPU 配置指南](https://docs.openvino.ai/2026/get-started/install-openvino/configurations/configurations-intel-npu.html)）；
2. NPU 目前对动态 shape 特性的支持仍是 preview（实验性）的。换言之，**只有 `Compiler-In-Plugin` 编译类型支持动态 shape**，`Compiler-In-Driver` 路径不支持；从 NPU40XX（Lunar Lake）平台起才提供该能力，并要求 Windows NPU 驱动的版本需在 32.0.100.4621 以上。

其中的第 2 条直接决定了我们写测试脚本的方法。因为 LLM 的提示词长度天然是动态的，如果放任 shape 忽大忽小，NPU 会为每种长度的组合都编译一份模型，这可能会导致它的首次加载速度被拖慢到分钟级，看起来就像是被卡死了一样。关于这一点，《[OpenVINO 动态 shape 支持](https://docs.openvino.ai/2026/openvino-workflow/running-inference/model-input-output/dynamic-shapes.html)》这篇文档中是这样说的：“每次遇到新的 shape 都要重新调用 `reshape()` 与 `compile_model()` 是极其耗时的（extremely time-consuming）”，并提示动态 shape 对性能与内存占用的影响取决于具体插件（CPU / GPU / NPU）与模型。所以我们在基于 NPU 编写测试脚本时需要先用如下设置把 shape 固定下来：

```python
props["MAX_PROMPT_LEN"] = 1024      # 固定 prompt 长度上限
props["MIN_RESPONSE_LEN"] = 128     # 固定最小生成长度
```

在这里，还有一个容易踩的坑需要注意：**不要绕过 genai 直接调用 `core.compile_model(model, "NPU")`**。OpenVINO 的 issue 仓库里就有人报告过这种写法会直接抛出 `to_shape was called on a dynamic shape`（见 [Issue #34617](https://github.com/openvinotoolkit/openvino/issues/34617)）；genai 的 `LLMPipeline`（[Python API 文档](https://docs.openvino.ai/2025/api/genai_api/_autosummary/openvino_genai.LLMPipeline.html)）会自行完成 reshape，必须走它；NPU 上的完整调用流程见 [OpenVINO GenAI 在 NPU 上的推理](https://docs.openvino.ai/2026/openvino-workflow-generative/inference-with-genai/inference-with-genai-on-npu.html)，Python 包本身见 [OpenVINO GenAI 仓库](https://github.com/openvinotoolkit/openvino.genai)。

### 项目使用说明

在 Windows 11 环境中，我们在上述测试工程中为实验配置所有的测试都可以通过 `run_all.ps1` 这个 PowerShell 脚本一键跑完，具体要执行的命令如下：

```powershell
cd examples/llm_backend_bench
powershell -NoProfile -ExecutionPolicy Bypass -File run_all.ps1
```

当然了，这个测试工程同样可以在 Linux 下运行，我们为此专门准备了相应的 `run_all.sh` 脚本，参数从 PowerShell 风格改成 GNU 长选项（`-SkipNpu` 对应 `--skip-npu`，`-Python` 对应 `--python`），但行为完全对齐：解释器优先级、代理变量清理、历史汇总的打印方式都一致。该脚本的执行命令如下：

```bash
cd examples/llm_backend_bench
./run_all.sh
```

上述两个一键脚本的行为一致，都会依次执行 OpenVINO 的 NPU / GPU / CPU 三设备测试，以及 Ollama 的 CPU / iGPU 两模式测试，并把每次运行的摘要追加到 `results/history.jsonl`，其执行效果如图 8 所示。

![图8：run_all.ps1 的执行效果](./img/test_backend_scripts.png)

**图 8**：`run_all.ps1` 的执行效果

上述测试的每一轮原始数据（环境信息、逐轮耗时、生成 token 数、显存占用）都会分别被保存到 `results/ov-*.json` 与 `results/ollama-*.json` 这两个文件中，图 8 中那些表格里的数字都来自这些文件，也可以按 `results/history.jsonl` 复现历史趋势。

为了让这些数字和文档不脱节，我们还在这个工程中设置了一个**离线自检程序**（`test_results_integrity.py`）：它校验 `results/*.json` 的结构与内部数值自洽（`tok_per_s` 与 `tokens / seconds` 是否吻合、均值是否等于逐轮平均），并用原始记录**复算**上表中的基线数值、与 README 逐项比对，最后确认两个 bench 脚本的命令行参数仍然可用。整个自检不需要 GPU / NPU / Ollama 服务，我们只需要在工程目录下执行如下命令即可：

```powershell
cd examples/llm_backend_bench
.venv\Scripts\python.exe -m pytest -q test_results_integrity.py
```

### 小结：这个工程踩过的坑

这个测试工程真正值得花时间的地方，其实不在考虑如何编写脚本，而在于如何想方设法地排掉一个个与模型无关的干扰项，我们现将其汇总到表 5 中，并附上解决方法。

|症状|原因|解法|
|---|---|---|
|`ImportError: Using SOCKS proxy, but the 'socksio' package is not installed`|本机 `ALL_PROXY=socks5h://...`，httpx 优先使用它|import 前 pop 掉代理变量；或 `pip install "httpx[socks]"`|
|`404 {"error":"model 'xxx' not found"}`，但 `ollama list` 里明明有|自起的 serve 指向了错误的模型仓库|用 `OLLAMA_MODELS` 环境变量显式指定仓库路径（脚本里对应 `--models-dir` 参数）|
|`bind: Only one usage of each socket address`|端口被残留的 `ollama serve` 进程占用|换一个端口，或结束残留进程|
|NPU 卡住十几分钟没有任何输出|① shape 未固定 ② 模型不适配 NPU|固定 `--max-prompt-len` / `--min-response-len`；改用 Qwen2.5 系列的 IR 模型|
|`to_shape was called on a dynamic shape`|绕过 genai 直接 `core.compile_model(model, "NPU")`|不能走这条路，必须使用 `LLMPipeline`|
|输出全是 `<think>...</think>`，正文被截断|Qwen3 默认开启思考模式（[官方博客](https://qwenlm.github.io/blog/qwen3/) 有说明）|脚本自动追加 `/no_think`；想保留思考则加 `--think` 并调大 `--max-tokens`|
|tok/s 低得离谱（低于 2）|tokenizer 计数写错|`encode(...).input_ids` 是 Tensor，长度必须用 `.get_size()` 取，不能用 `len()`|
|PowerShell 脚本报 “字符串缺少终止符” 之类的怪错|`.ps1` 存成了 UTF-8 无 BOM，中文被按 ANSI 解码|存成 UTF-8 with BOM|

**表 5**：这个测试工程中遇到的典型问题与解法

值得一提的是，表 5 中的第一条与之前提到的 “局域网部署的一个坑” 指向的是同一个病根：**代理是一个无声的干扰源**。`requests` 走代理时表现为 502，`httpx` 走代理时则直接抛出 `ImportError`。

## 补充实验 1：NPU / iGPU / CPU 三方推理后端选型实测

在之前的实验中，模型的部署与测试都是围绕 Ollama 本身的应用来展开的，我们在该过程中一直有意地回避了一个问题：**模型更适合跑在计算机的哪种计算单元上？** 当时，我们之所以能回避这个问题，部分原因是 Ollama 把 “部署模型” 这件事处理得太好了，它帮我们屏蔽了操作系统之下的硬件差异，让用户在进行部署模型的时候只需要执行 `ollama pull` 与 `ollama run` 命令即可，但这种便利所带来的代价是，它让我们从头到尾都没有机会对 “算力来源” 做过任何测量。

当然了，我当时之所以能回避讨论推理算力的来源还有一个更重要的原因，那就是之前用于实验的设备非常老旧，它的核显不具备支撑模型推理的基础能力，对它进行测试没有任何参考价值。而在我 2026-11 添置的这台计算机上，同时存在三套彼此独立的计算单元：

- **CPU**：通用计算核心，任何推理框架都能用，是最后的兜底；
- **NPU**：专为推理设计的低功耗单元，需安装 OpenVINO 工具链方可使用；
- **iGPU**：集成在处理器中的核显，走 Vulkan 后端即可被 llama.cpp 系框架调用。

本着科学的态度，我们显然不能单纯依靠直觉来判断这些计算单元在执行推理运算时实际存在着多少性能差距，于是就需要补做一次实验，通过对上述计算单元进行算力测试来为模型后端的选型提供可量化的依据。在上一节中，我们已经将该实验所需要用的测试脚本都固化到了一个名为 `llm_backend_bench` 的小项目中，并交代清楚了该项目的目录结构、NPU 工具链的硬约束、测试复现方式以及踩过的坑。接下来，我们会将重点讨论如何为本地部署的模型选择算力后端，其整体选择路径如图 9 所示。

![图9：本地部署模型的后端选择路径](./img/08-flowchart-inference-backend-selection.svg)

**图 9**：本地部署模型的后端选择路径

> [!TIP] 任务管理器的 NPU 面板
>
> 在执行测试的过程中，读者可以打开任务管理器的 NPU 面板来查看它被使用的情况，如图 10 所示。
>
> ![图10：测试脚本执行时的 NPU 面板](./img/test_NPU.png)
>
> **图 10**：测试脚本执行时的 NPU 面板

### 实测结果：三个后端的横向对比

按上文给出的命令执行完 `llm_backend_bench` 项目中的测试脚本后，我们会得到表 6 与表 7 中的数据，它们分别对应 OpenVINO 侧三个后端与 Ollama 侧 CPU / iGPU 的推理吞吐（两者口径不同：前者是含 prefill 的端到端吞吐，后者是纯 decode 吞吐）。但在具体分析这些数据之前，让我们先从整体来鸟瞰一下被测试的两条推理链路所落实到的计算单元，具体如图 11 所示。

![图11：两条推理链路的落点对照](./img/09-two-inference-paths.svg)

**图 11**：两条推理链路的落点对照

从图 11 中，我们可以看到同一台机器上的两条推理链路，能落到的计算单元并不相同。这也正是我们在这里想要通过实测数据来量化的差异。下面，让我们具体来分析一下实验得到的数据。

首先，表 6 中汇总的是同一实验里 4 次独立运行（时间横跨 2026 年的 11-16 到 11-18，模型 `OpenVINO/Qwen2.5-1.5B-instruct-int4-ov`，每次运行内部采样 3 轮：`--runs 3 --warmups 1 --max-tokens 128`；`results/` 里该模型现有的记录总数与取舍口径见下文 “关于图表取值口径” 一节）。

|设备|均值 tok/s（端到端）|极差|最好 / 最差|编译耗时（s）|来源|
|---|---|---|---|---|---|
|iGPU（Arc 140V）|57.21|7.36|59.73 / 52.37|2.55|本机实测（4 次独立运行）|
|CPU（Ultra 7 258V）|45.65|6.47|47.65 / 41.18|1.19|本机实测（4 次独立运行）|
|NPU（Intel AI Boost）|24.08|1.61|24.83 / 23.22|2.74|本机实测（4 次独立运行）|

**表 6**：OpenVINO 下 NPU / iGPU / CPU 的推理吞吐对比（4 次独立运行）

在这里，如果我们把 4 次独立运行的均值当作一组样本，那么 iGPU 为 57.21 ± 2.90 tok/s、CPU 为 45.65 ± 2.61 tok/s、NPU 为 24.08 ± 0.63 tok/s（总体标准差）。脚本内部 3 轮采样自身的标准差另见各 `results/ov-*.json` 的 `stddev_tok_per_s` 字段：iGPU 2.60~4.78、CPU 0.42~1.80、NPU 0.02~0.12。

需要说明的是，本次实验只执行了 4 次测试，它带来的样本量不足以支撑显著性检验，因此这里的结论应当被当作 “量级差异” 而不是 “精确比值”。我们之所以在表 6 中把 “极差” 与 “最好 / 最差” 一并列出来，正是为了让数值本身的漂移幅度一并呈现出来。另外，这组数据本身还暴露出如下两个与 LLM 无关的差异。

1. **解释器与依赖环境**：同一份代码在 Python 3.12 环境下测得 iGPU 41.43 / CPU 36.10 / NPU 22.80 tok/s，换到 3.14 的虚拟环境后，三者的数值一致更高，分别是：iGPU 41.43 → 57.21（+38.1%）、CPU 36.10 → 45.65（+26.4%）、NPU 22.80 → 24.08（+5.6%）。但这不能当作稳定结论：3.12 侧与表 6 同模型同口径（`OpenVINO/Qwen2.5-1.5B-instruct-int4-ov`、128 token × 3 轮）只有 `ov-20261115-142352`（iGPU / CPU）与 `ov-20261115-142428`（NPU）两条单点记录，撑不起区间；`ov-20261115-133612` 换的是另一个模型 `OpenVINO/Qwen3-1.7B-int4-ov`，拿它算百分比属于跨模型比较。3.14 侧也不是 4 次同条件，11-17 那次机器上还跑着别的任务、整体偏低。`results/` 里另外三份 3.12 记录（`ov-20261115-142323`、`ov-20261115-142530`、`ov-20261115-142558`）生成长度只有 32 / 32 / 16 token 且仅 1 轮，口径不同不参与对比。OpenVINO 版本号相同，差异既可能来自 Python 与依赖环境本身，也可能掺着运行条件的变化；具体归因本文没有拆开验证，这里仅作现象记录。

2. **机器负载**：4 次独立运行横跨 2026 年的 11-16 到 11-18，iGPU 分别为 57.61 / 59.73 / 52.37 / 59.12 tok/s，CPU 为 46.45 / 47.31 / 41.18 / 47.65 tok/s —— 11-17 那一次整体偏低，原因是当时机器上同时还跑着别的任务。这正是单次测速不足为凭的直接例证：结论（集显 > CPU > NPU）没有变，但数值本身会随环境漂移，这也正是表 6 要把 “极差” 一并列出来的原因。

上面用 OpenVINO 在 NPU 上做了横向对比，但 Ollama 本身能测的只有 CPU 与 iGPU。下面把 Ollama 侧的实测补齐。

### Ollama 侧：CPU 与 iGPU 的差距

为了让集显与 CPU 的差距能被压出来，模型换成了更大的 `qwen3:8b`（Q4_K_M，约 5.2 GB，模型卡见 [HF：Qwen/Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B)；各量化格式在体积与速度上的取舍见 [llama.cpp 量化工具说明](https://github.com/ggml-org/llama.cpp/blob/master/tools/quantize/README.md)）。这部分的测试与表 6 中的数据处于同一时间窗口内，同样做了 4 次独立运行、每次内部采样 3 轮（`results/` 里该模型共有 10 份记录，取舍口径见下文 “关于图表取值口径” 一节），结果如表 7 所示：

|模式|均值 tok/s（decode）|极差|最好 / 最差|是否进显存|来源|
|---|---|---|---|---|---|
|CPU 后端|9.90|0.91|10.30 / 9.39|否（`size_vram` = 0）|本机实测（4 次独立运行）|
|iGPU（Vulkan）|**18.30**|1.15|18.71 / 17.56|是（7.67~7.81 GiB）|本机实测（4 次独立运行）|

**表 7**：Ollama 下 CPU 与 iGPU 的推理吞吐对比（4 次独立运行）

表 7 汇总了这 4 次独立运行的均值、极差与最好 / 最差值。iGPU 侧始终是 CPU 的 1.8~1.9 倍（逐次比值在 1.80~1.92 之间），数值随机器负载小幅漂移。其中 “是否进显存” 一列来自 Ollama API 返回的 `size_vram` 字段，是比 “看曲线” 更硬的证据。另外，这里有一个关键的操作细节：Ollama 决定使用哪块设备是在**服务启动时**由环境变量决定的，运行期无法切换。默认情况下它会直接放弃集显，服务日志里会打印：

```text
dropping integrated GPU; to enable, set OLLAMA_IGPU_ENABLE=1
```

所以，我们在测试脚本中为两种模式分别拉起隔离的实例（使用不同端口），靠 `OLLAMA_IGPU_ENABLE=0/1` 控制后端。除此之外，Ollama 官方 [FAQ](https://docs.ollama.com/faq) 里还列出了几个与性能直接相关的环境变量：

- `OLLAMA_CONTEXT_LENGTH`：这个变量的默认值是按显存分档给出的（`ollama serve --help` 的环境变量说明写的是 “default: 4k/32k/256k based on VRAM”，分档阈值实现在源码 `server/routes.go`：显存 ≥ 47 GiB 给 256K、≥ 23 GiB 给 32K、其余给 4K），本机显存较小、实际落在 4k 一档，长上下文任务需要显式放大；
- `OLLAMA_FLASH_ATTENTION=1`：强制开启 Flash Attention，官方说明其在上下文增大时能显著降低内存占用；
- `OLLAMA_KV_CACHE_TYPE`：K/V cache 的量化类型，默认 `f16`，官方注明需要与 Flash Attention 同时启用；
- `OLLAMA_KEEP_ALIVE`：模型在内存中的驻留时长，默认 5 分钟对反复测速来说偏短；
- `OLLAMA_NUM_PARALLEL`：默认为 1，官方说明所需内存随 `OLLAMA_NUM_PARALLEL × OLLAMA_CONTEXT_LENGTH` 线性增长。

如果我们在本次实验中将以上这些变量一起调优，得到的结果会是：纯 CPU 9.10 tok/s → 开启 Flash Attention 并把 K/V cache 量化为 `q8_0` 后 9.24 tok/s（K/V 占用由 5760 MiB 降到 3060 MiB）→ 再把模型整体 offload 到集显后达到 15.36 tok/s（37 层全部落在 iGPU 上）。

需要说明的是，这里的 15.36 来自另一组单次测速，其上下文长度与驻留策略与上表不同，因此只能与它自己内部的数据横向比较，不宜与上表的 18.30 直接对比。

### 关于图表取值口径

在上面展示的数据图中，图 9 与图 11 里的 OpenVINO 侧的数据取自表 6（模型 `OpenVINO/Qwen2.5-1.5B-instruct-int4-ov`，4 次独立运行的均值），Ollama 侧的数据则取自表 7（模型 `qwen3:8b`，均值 18.30 tok/s）。两组数据的模型与精度不同，读数时需分开看。图 10 是 2026-12-12 复测批次中一次运行（`ov-20261212-161403`）的截图，面板上是单次运行的值，与表 6 的 4 次均值不是同一口径 —— 三个数字的出入在 1%~11% 之间，属于正常的批次与单次波动，不代表两种测法有分歧。

至于全文的各张表格，其中展示的吞吐数据全部为本机实测所获（表 6、表 7 与表 8 同属这一口径），原始记录保存在 `llm_backend_bench` 项目的 `results/` 目录下，包括 `results/ov-*.json`、`results/ollama-*.json` 与 `results/history.jsonl`。“均值” 是 4 次独立运行各自的平均值再取平均；表 6 的 “均值 tok/s（端到端）” 是 prefill 与 decode 混在一起的生成吞吐，表 7、表 8 的同名列则是纯 decode 吞吐，两者不是同一个口径、不能直接横向比较（定义见后文 “指标口径” 一节）；“极差” 是这 4 个值中最大值与最小值之差；“最好 / 最差” 取自同一组 4 次独立运行；“编译耗时（s）” 取最近一次运行的实测值 —— OpenVINO 首次加载模型要先完成图编译（本机首次运行 28.99 秒），此后命中磁盘缓存，重建开销降到 1.4~3.3 秒，这也是该列只有秒级的原因。

原始记录目前共 14 份 `results/ov-*.json`。表 6 只计入 2026-11-16 ~ 11-18 的 4 份（Python 3.14 环境），其余 10 份分三类用途：Python 3.12 环境的 6 份里，2 份（`ov-20261115-142352`、`ov-20261115-142428`）是下文 “解释器与依赖环境” 一条对照用的基线，3 份的单次生成长度只有 32 / 32 / 16 token、采样轮次为 1 轮，另 1 份是另一个模型 `OpenVINO/Qwen3-1.7B-int4-ov`（配套工程 README 的 B 组）；剩下 4 份是 2026-12-12 的复测批次，与表 6 同模型同口径，均值为 iGPU 57.61 / CPU 44.60 / NPU 23.78 tok/s（与表 6 相差不超过 2.3%），若一并计入则 8 次运行的合并均值为 iGPU 57.41 / CPU 45.12 / NPU 23.93，结论方向不变。

`results/` 目录里 `qwen3:8b` 一共留有 10 份结果记录（另有 1 份 `qwen3-coder:30b` 记录，对应表 8），表 7 只计入了 2026-11-16 ~ 11-18 的 4 份。被排除的 6 份分两类：2026-11-15 两份属于早期试跑，单次生成长度分别只有 64 与 16 token、采样轮次为 2 轮与 1 轮（后续固定为 128 token × 3 轮），模型体积记录也不一致（`size` 为 5.53 / 5.19 GiB，而计入的四份为 8.45 / 7.81 GiB，显存占用则是 7.67~7.81 GiB）；2026-12-12 的 4 份是复测批次，吞吐与计入批次吻合（均值 CPU 9.87 / iGPU 18.43 tok/s），但距计入批次已隔了将近一个月（2026-11-16 ~ 11-18 到 12-12，24~26 天），`size` 又记为 7.54 / 7.19 GiB（脚本并不显式设置上下文长度，记录里也没有 `num_ctx` 字段，这个差额的成因无法从现有材料判定），为保持同一时间窗的口径，不并入表 7 的均值。若把 10 份 `qwen3:8b` 一起复算，CPU 均值会变成 9.88 tok/s、iGPU 均值 17.80 tok/s。

### 小结：这次实验带来的判断

1. **选择算力设备时应该先看有没有现成推理后端可用，再看它能跑得多快。**
   Ollama 没有 NPU 后端，OpenVINO 虽然能跑，但要求固定 shape、对模型有适配要求，且动态 shape 至今仍是 preview 特性。换言之，如果我们想用上 NPU，代价就是换框架、锁参数。相比之下，iGPU 只需加一个启动时环境变量，就能把 `qwen3:8b` 从 9.90 tok/s 提到 18.30 tok/s（表 7 的 4 次独立运行均值，接近翻倍）。所以在这台机器上做日常推理，应当先吃掉这一档性价比最高的算力，再权衡要不要为 NPU 付工具链成本。

2. **换推理后端，往往意味着连运行环境也要一起换。**
   同一份 OpenVINO 代码在 3.12 与 3.14 环境下测到的差距会随基线取法摆动：3.12 侧与表 6 同模型同口径的运行只有 1 次，对应 iGPU +38.1%、CPU +26.4%、NPU +5.6%，是单点对照而不是区间；换一份不同模型（`OpenVINO/Qwen3-1.7B-int4-ov`）的 3.12 记录来当基线，同一组数字会变成 iGPU +4.3%、CPU +17.2%，但那已经不是同模型的比较；3.14 侧又是 4 次均值、其中一次机器上还跑着别的任务，区间里还混着轮间漂移，只能作为现象记录。这提醒我们：做性能对比时，“控制变量” 不只是固定模型与参数，模型版本与解释器、依赖版本同样是变量。

3. **模型的推理跑得慢往往不是它本身的问题。**
   冷编译、代理、端口冲突、UTF-8 BOM、tokenizer 计数 —— 这些与模型能力无关的因素，往往比模型本身更能决定最终看到的那个数字。这也正是我们之前坚持把 “部署链路” 与 “模型行为” 分开测试的原因：**只有先把干扰项清干净，模型的行为边界才是可信的。**

## 补充实验 2：在 32GB 共享内存的核显机器上跑 30B 级代码模型

在补充实验 1 中，我们回答的是 “在一台带 NPU 的机器上部署模型时，NPU / iGPU / CPU 该怎么选”，接下来这个实验要回答的是另一个问题：**如何判断一台机器到底能部署多大的模型？** 使用的设备依然还是我之前在 2026-11 采购的那台机器（这组实验于 2026-12 完成）。由于 Ollama 没有 NPU 推理后端（参考 “补充工作” 一节中相关说明），我们这次只在 CPU 与 iGPU 之间做测试，测的不是 “哪个后端更快”，而是 “内存还够不够装下模型”。另外，由于这台机器上的 CPU 与 iGPU 共享同一块物理内存，所以在部署模型时，模型权重、KV cache、Windows 本身、以及正在开的 IDE 全都要从这 32GB 的内存里分，这决定了问题的答案不是显卡的性能，而是这台机器能分配多少内存给模型做推理。

基于上述环境分析，我们将这次实验的主要目标设置为：确定 30B 级的代码模型在这台机器上能不能跑，如果能跑，就实测一下它能快到什么程度。不过，在正式开始实验之前，我们需要先把 “30B-A3B” 这类命名方式的规则读懂，以便后面在讨论实测数据和算内存账时能有个统一的标准。

### 前置知识：读懂 30B-A3B 的总参数、激活参数与内存占用

在浏览 Ollama 仓库的模型列表、或 llama.cpp 使用的 GGUF 文件名时，我们通常会在模型名称中看到 “30B-A3B” 这样的后缀。这类命名方式往往把几个经常被混用的量压在了一起。如果我们想要能准确地判断一个模型在自己所用的机器上能不能跑、能跑多快，就需要先分清楚下面这五个指标，了解它们各自决定的是不同的东西：

- **总参数量（Total Parameters）**：全部权重矩阵的元素总数。例如在这次实验中，我们在执行 `ollama show --verbose qwen3-coder:30b` 命令后，会看到 `parameters` 这一栏显示的是 30.5B。它决定**权重存储量**的下限，也是训练成本的量级来源，但这不等于该模型在执行推理时的计算量。
- **激活参数量（Active Parameters）**：单个 token 做一次前向传播时真正参与计算的参数。例如在这次实验中，模型的激活参数量约 3.3B。具体来说就是，该模型有 128 个专家（`expert_count = 128`），每个 token 只选 8 个（`expert_used_count = 8`）。它近似决定**单 token 的计算量**与**单 token 需要读入的权重量**。
- **模型权重存储需求**：总参数 × 每个权重的比特数。这个指标与激活参数没有直接关系。例如在这次实验中，Q4_K_M 下到本地计算机的两个口径都落在 16~18 GiB（CPU 后端 API 报 `size` = 18.28 GiB，iGPU 后端报 `size` = 16.28 GiB、`size_vram` = 16.03 GiB，详见后面的内存账）。
- **推理计算量**：每 token 的矩阵乘加次数，它与激活参数近似成正比。例如在这次实验中，Qwen3-Coder-30B-A3B 的激活参数（3.3B）略低于 Qwen3-8B 的 8.2B，因此单 token 的计算量应当介于 3B dense 与 8B dense 之间。
- **内存带宽与访存开销**：每 token 需要从内存搬进计算单元的字节数。MoE 在这里是双向的：单个 token 只读被选中的 8 个专家，但不同 token 选中的专家不同，长期看整个专家池都会被反复访问；而且这种读取是按索引散取的，不像 dense 那样可以顺序扫过大段连续权重。

> [!NOTE] 常见误读
>
> 把 “A3B” 读成 “3B 模型的显存需求”。正确的读法是：**显存 / 内存预算按总参数算，速度预算按激活参数算**。用 3B 量的内存去规划 30B-A3B，会在加载阶段就失败：MoE 省的是计算与访存，不是存储，128 个专家的权重一个都不能少。

除结构方面的因素之外，模型的实际推理性能还受以下几项影响。它们与参数量无关，却常常是决定性因素：

- **专家路由与调度开销**：每层 MoE 都要为 token 排序、按专家分组、再 gather / scatter 回来，这部分是纯开销；batch 小的时候摊销不掉。
- **权重访存模式**：dense 的权重可以顺序预取，MoE 按专家索引散读，CPU 侧的缓存命中率与预取效率都会下降。
- **内存带宽**：LPDDR5X 共享内存的理论带宽与 iGPU 实际能拿到的带宽相差很远，18 GiB 的权重已经把带宽吃得七七八八。
- **推理框架的 MoE 实现**：llama.cpp 在 CPU 与 Vulkan 后端上是两套 kernel，专家权重是否全部放进显存、按什么粒度搬运，会直接改变 tok/s。
- **CPU / iGPU 的计算与内存调度效率**：Lunar Lake 的 CPU 与 iGPU 共用一块 DRAM，iGPU 侧访问还要经过缓存与地址映射，调度效率天然不如独立显存。

上面这几项都是从模型结构与 llama.cpp 实现出发的**定性分析**，本机实验没有逐项拆开验证（既没有单独测路由开销，也没有把访存与计算分离），因此它们只能用来解释现象，不能当作量化结论。

### 模型选择：为什么是 Qwen3-Coder-30B-A3B

在选择要部署的模型时，我们通常首先会考虑模型的**总参数量与量化档位**，这决定了它能否顺利地被加载到机器的内存中。然后是每个 token 的**激活参数量**，激活参数量越低就意味着单 token 的权重读取量与计算量都越小，这决定了模型的推理速度。但在当前实验中，我们使用的是一台在没有独立显卡，且 CPU 与 iGPU 共享同一块物理内存的机器，就推理速度而言，它面对的是内存带宽，而不是算力。按这个口径，激活参数量较低的 MoE 模型**比总参数量相近甚至更小的 dense 模型更值得被优先考虑**。

> [!NOTE] 请注意
>
> 我们在这里说的只是基于本次实验设备的**模型选择顺序**，它并不会推导出 “MoE 在无独显设备上必然优于 dense” 的结论。因为 MoE 模型的实际推理速度还得取决于推理框架对 MoE 的实现质量、专家权重能否完全驻留显存、以及路由与调度开销能否被摊销（这几项因素在前文分析影响推理性能时已经展开过，此处不再重复）。

综合上述分析，我们最终将这次实验要部署的目标模型确定为 Qwen3-Coder-30B-A3B（即 `qwen3-coder:30b`）。它的总参数 30.5B，实际激活 3.3B、128 个专家中每 token 激活 8 个（见 [HF 模型卡](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct) 与 [Microsoft Foundry 模型目录](https://ai.azure.com/catalog/models/qwen--qwen3-coder-30b-a3b-instruct)），Ollama 仓库中该 tag 的架构标注为 `qwen3moe`；至于量化后的体积，有三个常见口径：官方模型库页面标 19 GB、本机 `ollama list` 显示 18 GB、API 返回 `size` 18.28 GiB，三者只是 GB/GiB 与统计范围不同，量级一致（见 [Ollama 官方模型库](https://ollama.com/library/qwen3-coder:30b)）。

另外，作为 Qwen3-Coder-30B-A3B 的对照组，我们的选择也很自然：就是此前已在同一台机器上测试过的 Qwen3-8B（dense，8B，5.2 GB）。不过，考虑到这两个模型在架构、规模与训练目标上都不一样，我们必须明确，它们之间的对照只能提供一个方向性的观察。

### 实测结果：CPU 与 iGPU 上的吞吐

实验的过程非常简单，我们同样只需要执行 `llm_backend_bench` 项目中的 `ollama_bench.py` 这个测试脚本即可（同样是 CPU 与 iGPU 两套隔离实例、每套 3 轮采样），得到的实测数据如表 8 所示。

|模式|均值 tok/s（decode）|极差|最好 / 最差|prefill tok/s|TTFT（热请求）|是否进显存|模型加载耗时（冷启动）|
|---|---|---|---|---|---|---|---|
|CPU 后端|17.90|1.26|18.35 / 17.09|332 ~ 356|0.082 s|否（`size_vram` = 0）|60.4 s|
|iGPU（Vulkan）|**27.79**|0.80|28.11 / 27.31|474 ~ 516|0.071 s|是（16.03 GiB）|175.5 s|

**表 8**：`qwen3-coder:30b` 在 CPU 与 iGPU 上的推理吞吐对比（每模式 3 轮采样）

> [!NOTE] “TTFT（热请求）” 是模型已驻留、3 轮样本取均值的结果，口径为 `load_duration + prompt_eval_duration`（含 prefill，不含冷启动的全量加载）；“模型加载耗时” 则是冷启动时日志里的 `llama-server started in ...`。两者不是同一个量，不能混读。

在对照了表 8 与表 7 中的实测数据之后，我们可以得到如下三点结论：

1. **能跑，而且不慢**：本次实验在 iGPU 上 3 轮采样的均值 27.79 tok/s，高于同机测 Qwen3-8B 时的 4 次独立运行均值 18.30 tok/s。不过这一组对照的口径差异不少，不能直接当作 “MoE 比 dense 快” 的证据，关于这点，我们稍后会做详细讨论。
2. **集显优势反而收窄**：本次实验测得 iGPU / CPU = 1.55 倍，而之前测 Qwen3-8B 时得到的是 1.85 倍。这样一来，模型越大，iGPU 相对 CPU 的**倍数优势**反而越小，这与 “模型越大使用核显就越划算” 的直觉相反。一个说得通的解释是：这两个模型在**每 token 实际激活的参数量**上并不是 “30B 比 8B 大” 的关系 —— Qwen3-Coder-30B-A3B 激活 3.3B、每 token 只取 128 个专家中的 8 个，单 token 要搬进计算单元的权重反而比 8B dense（8.2B 全量激活）更少，CPU 后端因此没有被拖得更惨，而 iGPU 的相对优势也就没那么突出。不过这两组数字的口径并不统一（Qwen3-8B 是 4 次独立运行 × 每次 3 轮、上下文用默认值，Qwen3-Coder-30B-A3B 是单次运行内 3 轮、上下文 16384，且两者的实际生成长度也不同），所以这里只能当作方向性观察，不足以做出 “MoE 在核显上更划算” 的结论。
3. **加载耗时是 iGPU 的代价**：在本次实验中，iGPU 首次加载模型要 175.5 s（要把 16 GiB 权重搬进显存并编译计算图，日志中的 `llama-server started in 175.45 seconds`），CPU 则只要 60.4 s。由于 `OLLAMA_KEEP_ALIVE=30m`，模型会在内存里驻留半小时，所以日常使用中这笔开销只付一次。

下面，让我们来具体分析一下**上述对照能说明什么、不能说明什么。** 被测的两个模型之间至少有三层差异，其中任何一层都足以单独影响 tok/s：

- **架构不同**：本次实验使用的 Qwen3-Coder-30B-A3B 是 MoE 模型（总参 30.5B、激活 3.3B），而之前测的 Qwen3-8B 是 dense 模型（总参 8.2B，全量激活）。
- **规模与训练目标不同**：Qwen3-Coder-30B-A3B 是 code-instruct 的 30B 级模型，Qwen3-8B 是通用 instruct 的 8B 模型。两者的输出分布不一样，前者的代码类输出常常更长、更少提前终止，decode 阶段的负荷并不对等。
- **采样口径与运行条件不同**：针对 Qwen3-8B 的测试是 4 次独立运行 × 每次 3 轮、上下文使用默认值；而针对 Qwen3-Coder-30B-A3B 的这一测试是单次运行内 3 轮、上下文后来调到 16384。更关键的是，Qwen3-Coder-30B-A3B 这组测试在 `--max-tokens 128` 的限制下实际只生成了 31 个 token（模型自行结束），而 Qwen3-8B 那组测试生成了 128 个 token。很显然，Qwen3-Coder-30B-A3B 模型处理短序列的 KV cache 更小、固定开销摊得更薄，decode 阶段的 tok/s 天然偏乐观。

正是基于上述这些分析，本次实验的实测结果只能被定位为**工程观察**：在我当前所在的软硬件环境及测试条件下，Qwen3-Coder-30B-A3B 的实测生成速度超过 Qwen3-8B。这至少说明了模型的总参数量并不能单独决定它的实际推理速度，单 token 的激活参数量，以及推理后端的实现也是重要的影响因素，但这并不足以构成 “MoE 架构性能优于 dense 架构” 的因果证明。

### 工具调用与接口兼容性

值得一提的是，Qwen3-Coder-30B-A3B 要真正接进日常编程流程，除了 “会写代码” 还得 “会调工具”。在本次实验中，我用 Ollama 的 `/api/chat` 传入两个函数定义（`read_file`、`grep`），实测结果显示该模型可以正确地产出工具调用指令，具体如下。

```json
{"tool_calls":[{"id":"call_4u0kjb6v","function":{"name":"grep","arguments":{"pat":"def main"}}}]}
```

此外 `POST /v1/chat/completions` 的 OpenAI 兼容端点也正常工作（接口约定见 [OpenAI 兼容接口文档](https://docs.ollama.com/api/openai-compatibility)，带 `Authorization: Bearer ollama` 头），这一点对编辑器插件（如 Continue、Cline）很关键，因为它们通常默认走 OpenAI 协议。

### 内存账：32GB 共享内存里能装下什么

在分析模型的内存占用情况之前，我们需要先把这台机器上的内存使用划分成如下三个部分，因为将它们混在一起算是没有意义的：

- **模型权重占用**：Q4_K_M 下 16~18 GiB（即上面 `size` / `size_vram` 那两个口径），只要模型常驻，这部分就一直在。
- **KV cache**：与上下文长度线性相关。按后文 “指标口径” 一节的推算，Qwen3-Coder-30B-A3B 模型在 256K 上下文下要 24 GiB，压到 16K 只要 1.5 GiB —— 同一个模型、同一份权重，只动这一个旋钮，内存账差出 20 GiB 以上。
- **运行时缓冲与系统占用**：compute buffer、Vulkan 中转缓冲、Windows 本身，以及日常开着的 IDE 与浏览器。31.49 GiB 扣掉前两项，剩下的才是它们的地盘。

不过，Qwen3-Coder-30B-A3B 模型能在机器上跑起来是一回事，在它跑起来之后，机器的操作系统还能被流畅使用是另一回事。本次实验过程中最惊险的一幕发生在第一次调用时，其情况如表 9 所示。

|状态|系统可用内存|现象|
|---|---|---|
|模型卸载|24.22 GiB|一切正常|
|模型常驻|**0.42 GiB**|页面交换严重，生成速率跌到 1.74 tok/s|

**表 9**：模型常驻与否对整机可用内存的影响（整机物理内存 31.49 GiB）

> [!NOTE] 口径说明
>
> 表中数字取自 Windows 任务管理器的 “内存” 面板。界面把单位标成 “GB”，实际数值是二进制单位 GiB（1 GiB = 2³⁰ 字节），全文统一按 GiB 记。

产生上述现象的根本原因在于模型的上下文长度。这台机器上运行的 Ollama 是**桌面版（带 UI 的 `ollama app`）**，它的上下文长度存在 SQLite 的设置表里，实测初始值为 **262144**（256K）：

```sql
-- %LOCALAPPDATA%\Ollama\db.sqlite
select context_length, models from settings;
-- 262144 | E:\ollama
```

这与前文 “落在 4k 一档” 并不矛盾：命令行走的是按显存分档算出的默认值 —— 服务启动日志里记的是 `msg="vram-based default context" total_vram="18.0 GiB" default_num_ctx=4096`（纯 CPU 实例则记 `total_vram="0 B"`），两者都没到 23 GiB 那一档；桌面版把 `db.sqlite` 里的显式值随启动参数交给 runner，覆盖了这个默认。

256K 上下文的 KV cache 配上 Qwen3-Coder-30B-A3B 模型，会把 32GB 内存彻底吃干 —— 系统被迫换页，于是出现了 “模型明明在显卡上，速度却只有 1.74 tok/s” 的怪象。**这个数字比纯 CPU 还慢 10 倍**，如果当时不去查内存占用，很容易误判成 “当前机器跑不动 Qwen3-Coder-30B-A3B 模型”。要想解决这个问题，我们需要修改一下 Ollama 的上下文长度设置，具体方法有两个：

1. **环境变量**：`OLLAMA_CONTEXT_LENGTH`，对命令行直接起的 `ollama serve` 生效。

    ```powershell
    [Environment]::SetEnvironmentVariable("OLLAMA_CONTEXT_LENGTH","16384","User")
    ```

2. **桌面版 UI 的设置项**：`db.sqlite` 里的 `settings.context_length`，对桌面版 `ollama app` 生效。

    ```sql
    update settings set context_length = 16384;
    ```

需要说明的是，在本次实验的设备上，我们实际上只需改第 2 条即可，因为这台机器安装的是 Ollama 的桌面版，它只认 `db.sqlite` 里的相关设置项，环境变量管不到它。在这里，我们之所以将第 1 条也一并列出，是为了兼顾以命令行方式启动 `ollama serve` 的场景。另外，在完成修改之后，请务必要记得**重启 Ollama 应用**（因为该设置只在启动时被读取），模型常驻时系统可用内存回到可接受水平，热请求速率也随之恢复到表 8 中 iGPU 后端的水平。

### 小结：这次实验带来的判断

1. **在无独显机器上，可部署模型的上限比想象中宽。** 前提是内存装得下，且选的是激活参数较低的模型，例如在这次实验中，约 18 GiB 的 Qwen3-Coder-30B-A3B（30.5B 总参、3.3B 激活）在我的设备上能跑出 27.79 tok/s，工具调用与 OpenAI 兼容接口都齐备，单请求的生成速度也到了交互可用的量级。

   但要说明的是：本次实验没有实测模型的**代码生成速度**，我们测速用的提示词是 “用一句话解释什么是 NPU”（在设置了 `--max-tokens 128` 参数的情况下，模型实际只生成了 31 个 token），工具调用也只演示了一个 `grep` 例子，因此 “本地代码补全 + 简单重构” 这类任务能否胜任，需要另做一组代码任务基准才能下结论，这里能确定的只是 “接口与速度够用”。另外这个结论只在 “内存够 + 上下文压到 16K 量级” 的前提下成立；一旦开回 256K 上下文，同一个模型会被换页拖到 1.74 tok/s。

2. **内存账必须先算清楚。** 32GB 共享内存下，18 GB 权重 + 256K 上下文 = 系统被吃干。**上下文长度是这里最关键的一个旋钮**，它比模型选择本身更能决定会不会遇到 “慢得像不能用” 的体验。

3. **桌面版 Ollama 的设置藏在数据库里。** 改 `OLLAMA_CONTEXT_LENGTH` 环境变量对它无效，只能改 `db.sqlite` 的 `settings.context_length`，并且重启应用 —— 这是本次实验中最隐蔽的一个坑。

## 指标口径：这篇笔记测了哪些、没测哪些

上文几张表里的 “tok/s” 在不同语境下指的不是同一个东西，混起来读会得出错误结论。下面把用到的指标按定义列清，同时明确标出未测项 —— 这些空白是有意留下的，不是遗漏。

- **模型加载时间**：从服务启动到模型可服务，取 Ollama 日志里的 `llama-server started in ...`。表 8 的 60.4 s / 175.5 s 是**冷启动**值；而 `results/*.json` 里的 `load_seconds` 是**单次请求内**的加载耗时（模型已驻留时接近 0），两者不是一回事，不能混用。
- **首 Token 延迟（TTFT）**：脚本按 `ttft_seconds = (load_duration + prompt_eval_duration) / 1e9` 计算，即从请求发出到第一个 token 返回，**包含加载与 prefill**。它没有剥离网络往返与排队时间，因此是偏高估计（TTFT / TPOT 与吞吐的官方定义见 [OpenVINO GenAI 性能指标](https://openvinotoolkit.github.io/openvino.genai/docs/guides/performance-metrics)）。
- **Prefill 吞吐**：`prompt_eval_count / prompt_eval_duration`。表 8 里的 332~356 / 474~516 tok/s 属于这一项，但 prompt 只有 20 个 token —— **短 prompt 的 prefill 吞吐不能外推到长上下文**：prompt 变长后注意力部分的成本从 O(n) 走向 O(n²)，吞吐会明显下滑。
- **Decode 吞吐**：`eval_count / eval_duration`，即生成阶段每秒产出的 token 数。表 7 与表 8 的 “均值 tok/s” 属于这一项，**不含 prefill**，因此不能拿它当 “端到端响应速度”。
- **端到端生成吞吐**：`输出 token 数 / 整个 generate 调用的墙钟耗时`，prefill 与 decode 混在一起。表 6（OpenVINO 侧的 `ov_bench.py`）用的就是这个口径 —— 脚本里 `tps = n_tokens / dt`，而 `dt` 包住了整段 `pipe.generate(...)` 的耗时（该 API 不返回分阶段的 `perf_metrics`，详见脚本注释）。所以在同一份硬件上，它天然**低于**纯 decode 吞吐，与表 7 / 表 8 不可直接对比。
- **平均生成速度**：本文表里的均值都是 “每轮 tok/s 再取平均”，不是 “总 token 数 / 总耗时”；当各轮生成长度差异较大时，这两种算法会分 叉。
- **峰值内存占用**：只记录了 Ollama API 返回的 `size` / `size_vram` 与任务管理器里的 “可用内存” 这两个**瞬时快照**，没有采样 RSS 曲线，因此**没有峰值数据**（这也解释了表 9 为什么只能给 “模型卸载 / 模型常驻” 两个状态点）。
- **KV Cache 占用**：只在 `qwen3:8b` 的环境变量调优里从日志读到过（5760 MiB → 3060 MiB），30B 场景**没有直接测量**，只能按下面的公式推算。

未测项还有两项值得一提：长 prompt（>1K token）下的 prefill 表现，以及 TPOT 与分位延迟（P50 / P95）—— 这两项都需要专门的压测脚本，本文没有做。并发扩展性另在 “工程化落地 → 并发限流” 一节补测（表 12），但那一组用的是 3B 模型与独立实例，结论不能直接外推到本文的 8B 与 30B 配置；该组的 iGPU 数据已确认模型全量 offload（`size_vram` 与 `size` 相等），早期那组 `size_vram` 为 0 的读数不在此列。

**没有官方基准可对标**：本文几张表都没有 “官方基准” 这一列，原因是官方文档并没有提供同模型、同硬件、同量化条件下的 tok/s 对照数据；官方文档只用于行为与参数说明（如 `OLLAMA_NUM_PARALLEL` 等）。[OpenVINO 性能基准](https://docs.openvino.ai/2026/about-openvino/performance-benchmarks.html) 列的是官方口径下的设备与模型组合，与本文的对照并不重叠。因此文中的 “快” 与 “慢” 只有在本文自己测出的数据之间才成立。

KV cache 的容量可以按模型结构与上下文长度直接推算（以下是**推导值**，不是实测值）：

```text
每 token 的 KV cache 字节数 = 2 × 层数 × KV 头数 × head_dim × 每元素字节数

qwen3-coder:30b（qwen3moe）：2 × 48 层 × 4 个 KV 头 × 128 × 2 B(f16) ≈ 96 KiB/token
    context 262144 → 96 KiB × 262,144 ≈ 24 GiB
    context  16384 → 96 KiB ×  16,384 ≈ 1.5 GiB

qwen3:8b（qwen3）：2 × 36 层 × 8 个 KV 头 × 128 × 2 B(f16) ≈ 144 KiB/token
    context 40960  → 144 KiB × 40,960 ≈ 5.6 GiB（与日志中的 5760 MiB 吻合）
    换成 q8_0（1 B/元素）→ 约 2.8 GiB（日志为 3060 MiB，差额来自对齐与元数据开销）
```

层数、KV 头数与 head_dim 均取自 `ollama show --verbose` 的 metadata（`qwen3moe.block_count = 48`、 `attention.head_count_kv = 4`、`key_length` / `value_length` = 128）。这组推算顺带解释了表 9 的现象：18 GiB 权重 + 24 GiB（256K）KV cache ≈ 42 GiB，远超整机 31.49 GiB 物理内存，系统必然换页。

## 工程化落地：安全、多租户与稳定性

本节讨论的都是服务化层面的工程问题，不再涉及新的性能实测，示例配置沿用 `llama3.2:3b`。

前面所有实验都默认 “服务就在 localhost、只有一个人在单独使用”。一旦把这套 LLM 服务真正放进团队或产品环境，就会立刻冒出三个新问题：**谁来鉴权、并发打过来怎么办、模型答不出来时系统怎么办**。这一节先交代服务框架的选型依据 —— 也就是为什么这台机器上用的是 Ollama 而不是 vLLM，再把这三件事拆开讲。

### 服务框架选型：为什么这台机器上没有用 vLLM

先说清楚一件事：全文用的都是 Ollama，不是因为别的框架不好，而是 **平台约束**。前面几轮实验反复强调过，这台机器只有 Windows 11 与一块 Arc 140V 核显（共享内存），没有独立显卡 —— 而主流推理服务框架的第一道门槛，就卡在 GPU 平台支持上。

| 框架 | 官方文档给出的硬件支持 | 在本机的落地成本 |
|---|---|---|
| **Ollama** | NVIDIA 走 CUDA、AMD 走 ROCm、Apple 走 Metal，Windows 与 Linux 走额外 GPU 支持（Vulkan） | 原生安装、包装完即用，本文全部实验的基础 |
| **llama.cpp `llama-server`** | CPU、Apple Metal、Vulkan 等本地后端，提供 OpenAI 兼容的 HTTP 服务 | 要自行取二进制或编译、自管权重与量化参数；Ollama 底层的推理服务就是它 —— 补充实验 2 日志里那行 `llama-server started in 175.45 seconds` 出自这一层（实测） |
| **vLLM** | NVIDIA CUDA、AMD ROCm、Intel XPU、Apple Silicon；CPU 另有 Intel / AMD x86 等路径 | GPU 安装页要求 **OS: Linux**，并写明 “vLLM does not support Windows natively”，Windows 上需走 WSL2；Intel XPU 路径还要拉源码构建、安装 `vllm-xpu-kernels` 与 OneAPI 依赖 |
| **TensorRT-LLM** | 官方 “Supported Hardware” 一节只列 NVIDIA GPU 架构（Blackwell / Hopper / Ada Lovelace / Ampere 等） | 需要 NVIDIA GPU，本机不满足 |
| **TGI** | 官方 Intel 路线是 Intel Data Center GPU（Max1100 / Max1550）走 Docker 镜像；CPU 路线依赖 Intel Extension for PyTorch | 面向数据中心卡与服务器，不是消费级核显 |

**表 10**：本地可选推理服务框架的官方硬件支持与本机落地成本对照

表中信息分别来自 [Ollama 硬件支持文档](https://docs.ollama.com/gpu)、[llama.cpp `llama-server` 说明](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)、[vLLM 官方安装文档](https://docs.vllm.ai/en/stable/getting_started/installation/)、[vLLM GPU 安装页](https://docs.vllm.ai/en/stable/getting_started/installation/gpu.html)、[TensorRT-LLM 支持硬件](https://nvidia.github.io/TensorRT-LLM/latest/supported-hardware.html) 与 [TGI 的 Intel GPU 部署文档](https://huggingface.co/docs/text-generation-inference/en/installation_intel)。

这里最容易被误解的是 vLLM：它的 Intel XPU 后端确实把 “Intel ARC GPU” 写进了支持硬件列表，所以 “vLLM 跑不了核显” 这个说法并不准确 —— 准确的说法是，**在这台 Windows 机器上要把 vLLM 跑起来，得先付出 WSL2 加源码构建的代价**，而它换来的是连续批处理与 PagedAttention 这类为高并发场景设计的优化。

生产级服务框架也是在这个方向上做文章的：[Efficient Memory Management for Large Language Model Serving with PagedAttention（arXiv:2309.06180）](https://arxiv.org/abs/2309.06180) 用分页式的 KV cache 管理把显存浪费降到接近零，同等延迟下的服务吞吐因此提升 2~4 倍。理解了它，就能明白 “显存预算 ≈ 并发数 × 上下文长度” 这个经验公式背后的工程动机。

这些能力值不值得为它折腾，取决于负载形态：

- **本文的实验场景（单机、单人使用）**：不值得。vLLM 的核心价值 —— PagedAttention 带来的显存利用率提升、连续批处理带来的吞吐增益 —— 都要靠 “多个请求同时打进来” 才能兑现。单机一个人用，`OLLAMA_NUM_PARALLEL=1` 的排队模型（见后文的 “并发限流” 一节）已经够用，省下的搭建成本远比省下的算力值钱。
- **换成有独显、多人共用的服务器时**：结论会反过来。那时 PagedAttention 就不再只是 “读过的论文” —— 上面引的那篇正是 vLLM 的设计基础；再加上 OpenAI 兼容 API 与 Prometheus 指标暴露（见 [vLLM 快速上手](https://docs.vllm.ai/en/stable/getting_started/quickstart/) 与 [生产指标文档](https://docs.vllm.ai/en/stable/usage/metrics.html)），它才是这类场景的默认答案。

所以这张表不是 “谁更强” 的排名，而是 “在什么硬件上该选谁” 的映射：先看硬件平台对不对，再看负载形态，最后才比功能。

### 鉴权：Ollama 本身没有用户体系

Ollama 的定位是 “本地工具”：官方 FAQ 写明它默认绑定 `127.0.0.1:11434`，绑定地址可以改；而本地 API 并不提供 API Key 或用户体系，官方给出的对外暴露方案是 “放在代理服务器之后”，由代理决定转发规则与必要的请求头校验（FAQ 中的《How can I use Ollama with a proxy server?》一节）。

换句话说，如果直接把绑定地址改成 `0.0.0.0`，就等于把一个没有鉴权的模型服务裸露在局域网上，这一点必须先说清楚（详见 [Ollama 官方 FAQ](https://docs.ollama.com/faq)）。

工程上的常规做法是：让 Ollama 继续只监听回环地址，在它前面放一层反向代理（Nginx / Caddy / API Gateway），由代理负责 TLS 终止与鉴权。三层的职责划分与建议做法见下表 11。

|层次|职责|建议做法|
|---|---|---|
|Ollama 服务|只监听回环地址，不直接对外|保持默认绑定，外部流量一律经过代理|
|反向代理|TLS、API Key 校验、限流、访问日志|校验失败直接返回 401 / 403，不转发到后端|
|业务服务|持有密钥、拼装 prompt、做降级|密钥只放在服务端环境变量或密钥管理服务里，绝不下发到前端|

**表 11**：LLM 服务的分层安全架构

多租户之间还要注意 **prompt 与模型资源的隔离**：共享同一个 Ollama 实例时，不同租户的请求会进入同一个并发队列，互相挤占显存与 K/V cache。若租户之间需要硬隔离，就为每个租户（或每个环境）起独立实例，并用 `OLLAMA_MODELS` 环境变量为各实例指定独立的模型仓库目录。

### 并发限流：让排队发生在可控的地方

Ollama 的并发模型是 “排队制” 而非 “抢占制”：默认 `OLLAMA_NUM_PARALLEL=1`，即同一时刻只处理一个请求，其余进入队列；官方同时说明所需内存随 `OLLAMA_NUM_PARALLEL × OLLAMA_CONTEXT_LENGTH` 线性增长。实践中有三个可调项：

- `OLLAMA_NUM_PARALLEL`：允许同时处理的请求数，调大之前先按上面的公式估算显存与 K/V cache 预算；
- `OLLAMA_MAX_QUEUE`：排队上限（官方 FAQ 给出的默认值是 512），超过后新请求直接被拒；官方同时说明，请求过多时服务端会返回 `503` overloaded 错误，避免无限堆积演变成超时雪崩；
- `OLLAMA_MAX_LOADED_MODELS`：常驻内存的模型数上限，决定 “换模型” 时是否需要重新加载（冷启动代价很高）。

限流最好做在**业务侧**而不是只依赖服务端队列：按租户配额做令牌桶，超配额直接快速失败，比让请求在队列里排到超时更可控。

#### 实测：`OLLAMA_NUM_PARALLEL` 到底能换来多少吞吐

上面那句 “随 `NUM_PARALLEL × CONTEXT_LENGTH` 线性增长” 说的是**内存**，不是吞吐。为了看清后者，本文单独起了一套实例（端口 11500，不影响日常的 11434），模型 `llama3.2:3b`、`num_predict=128`、`temperature=0`、`OLLAMA_CONTEXT_LENGTH=4096`，CPU 与 iGPU 各测一遍，两次独立运行、每次三轮采样（每档 6 个样本），结果如表 12 所示。压测脚本已随笔记入库（`examples/llm_backend_bench/parallel_bench.py`），原始数据在同目录的 `results/parallel-*.json`。

|后端|`OLLAMA_NUM_PARALLEL`|单请求 tok/s（并发 1）|并发数 = `NUM_PARALLEL` 时的聚合 tok/s|扩展比|
|---|---|---|---|---|
|CPU（8 核）|1|21.4 ~ 24.8|21.5 ~ 24.4|1.01×|
|CPU（8 核）|2|23.8 ~ 24.2|30.3 ~ 33.6|1.34×|
|CPU（8 核）|4|23.3 ~ 24.1|39.2 ~ 52.7|2.09×|
|iGPU（Arc 140V）|1|38.1 ~ 39.6|38.9 ~ 39.5|1.00×|
|iGPU（Arc 140V）|2|38.0 ~ 39.6|66.7 ~ 70.0|1.76×|
|iGPU（Arc 140V）|4|38.2 ~ 39.8|119.0 ~ 126.3|3.15×|

**表 12**：`OLLAMA_NUM_PARALLEL` 与并发请求数对吞吐的影响（两次独立运行 × 每次三轮 = 每档 6 个样本，表中为这 6 个样本的取值区间；扩展比 = 同一档聚合 tok/s 均值 ÷ 单请求 tok/s 均值。`NUM_PARALLEL=1` 的两列本是同一次测量，实测仍有 1%~2% 的轮间漂移，故按区间记。`results/` 目录下另有 1 份 2 轮采样的试跑记录（`parallel-20261210-142135.json`，且缺 CPU 的 `NUM_PARALLEL=1` 档），因口径不全未计入本表。iGPU 各档的 `size_vram` 与 `size` 相等（2.18 / 2.49 / 2.95 GiB），说明模型确已全量 offload）

几点可以直接读出来的结论：

1. **调大 `NUM_PARALLEL` 不会让单个请求变快。** 单请求速率在各档之间基本持平：CPU 21~25 tok/s、iGPU 38~40 tok/s，从 1 调到 2 或 4 都没有明显变化 —— 算力总量没变，只是把同一份算力切成多个槽位。（CPU 侧三档的单请求均值依次为 23.3 / 24.1 / 23.7 tok/s，差异在轮间漂移量级内，不构成 “并发越高单请求越快” 的规律。）
2. **它只在真有并发请求时才抬吞吐，抬多少取决于后端。** CPU 侧 4 路并行做到 2.09 倍（49.6 tok/s），iGPU 侧做到 3.15 倍（122.7 tok/s）。差别来自后端：iGPU 一次处理多个序列时，权重读一遍就摊给多个 token，带宽利用率明显提高；8 核 CPU 在 4 路并行时线程已经超订，单路的等待时间随队列拉长（见下一条的排队比）。
3. **并发数超过 `NUM_PARALLEL` 就是纯排队。** 以 4 倍 `NUM_PARALLEL` 的并发压过去，总耗时是单请求的 3.7~7.9 倍（CPU 三档依次为 3.71 / 5.82 / 7.92，iGPU 为 3.92 / 4.47 / 5.46，两次运行的重合度很高），延迟随队列长度近似线性增长 —— 这就是 “排队制” 的直接代价，也是限流必须做在业务侧的原因。
4. **小模型上同样看得出 iGPU 的优势。** `llama3.2:3b` 单请求 CPU 均值约 23~24 tok/s、iGPU 约 39 tok/s，约 1.7 倍；4 路并发时差距拉到 2.5 倍（49.6 → 122.7 tok/s）。⚠️ 顺带更正本文早期的一处数据：最初记录的 iGPU 单请求 16.2~16.6 tok/s 是在 Vulkan 后端尚未真正生效时测的（API 报告 `size_vram` 为 0，模型没有进显存），据此得出的 “小模型上看不出核显优势” 的结论并不成立；本次重测中 iGPU 的 `size_vram` 与 `size` 相等，说明模型已全量 offload。

测量边界也交代一下：每档两个独立运行、共 6 个样本，prompt 固定在 20 个 token 上下，只测了一个 3B 模型，且用的是独立实例（`OLLAMA_CONTEXT_LENGTH=4096`，与日常的 16384 不同）。因此这组数字适合看趋势，不宜当作基准值。压测脚本已纳入 `examples/llm_backend_bench/parallel_bench.py`，原始 JSON 在同目录的 `results/` 下，按同样配置即可复跑。

### 超时与熔断：把 “慢” 变成 “失败”

LLM 的尾延迟波动很大（本文前面测到的延迟变异系数就是证据），因此每次调用都必须有超时，而且要分两层：

- **连接 / 首 token 超时**：客户端 `timeout` 要小于网关的总超时，否则网关先断开、客户端还在干等；
- **整体生成超时**：按业务可接受的等待时间设定上限，并配合 `num_predict`（最大生成 token 数）限制单次请求的产出规模。

熔断的判据不要只看错误率，还要看**延迟**：连续若干次超过阈值的慢请求同样应触发熔断，把流量切到降级路径；熔断打开后进入半开状态，用一次试探性请求验证服务是否恢复。

### 降级策略：给 “模型答不出” 准备后手

LLM 会超时、会限流、会胡编，三者都不该直接变成用户看到的 500。常见的降级层次（从上到下依次尝试）：

1. **缓存命中**：相同或高度相似的 prompt 直接返回历史结果；
2. **换小模型**：主模型超时或超出预算时，切到同系列的小尺寸模型；
3. **规则兜底**：FAQ、关键词匹配、模板回复；
4. **人工接管**：对高风险问题（例如会触发资金动作的问答）转人工审核。

流式接口还要单独准备重连逻辑：客户端断开后，服务端这一轮生成其实仍在消耗算力，所以重连策略应接受一次重复消耗，而不是无限重试。

### 上线前检查清单

把上面的要点收敛成一张可以直接对照打勾的清单（表 13）：

|检查项|判据|
|---|---|
|绑定地址|Ollama 只监听回环地址，对外只经代理|
|鉴权|代理层校验 API Key / mTLS，密钥不下发前端|
|并发|按显存预算设置 `OLLAMA_NUM_PARALLEL` 与队列上限|
|超时|客户端超时 < 网关超时 < 业务 SLA|
|熔断|错误率与尾延迟双阈值，触发后切小模型或规则兜底|
|隔离|多租户独立实例或独立 `OLLAMA_MODELS` 模型仓库|
|可观测|记录 `eval_count` / `eval_duration`，以 P95 而非均值评估延迟|

**表 13**：LLM 服务上线前的安全与稳定性检查清单

## 参考资料

- 文档资料：
  - [Ollama 官方文档](https://ollama.com/docs/)
  - [Ollama API 文档](https://github.com/ollama/ollama/blob/main/docs/api.md)
  - [Ollama 硬件支持文档](https://docs.ollama.com/gpu)
  - [Ollama 官方 FAQ](https://docs.ollama.com/faq)
  - [Ollama OpenAI 兼容接口文档](https://docs.ollama.com/api/openai-compatibility)
  - [vLLM 官方安装文档（支持的硬件平台）](https://docs.vllm.ai/en/stable/getting_started/installation/)
  - [vLLM GPU 安装页（要求 OS 为 Linux、Windows 需 WSL2、Intel XPU 需源码构建）](https://docs.vllm.ai/en/stable/getting_started/installation/gpu.html)
  - [vLLM 快速上手（OpenAI 兼容 API 服务）](https://docs.vllm.ai/en/stable/getting_started/quickstart/)
  - [vLLM 生产指标文档（Prometheus）](https://docs.vllm.ai/en/stable/usage/metrics.html)
  - [TensorRT-LLM 支持硬件](https://nvidia.github.io/TensorRT-LLM/latest/supported-hardware.html)
  - [TGI：在 Intel GPU 上部署（Max1100 / Max1550 + Docker）](https://huggingface.co/docs/text-generation-inference/en/installation_intel)
  - [OpenVINO NPU Device 官方文档](https://docs.openvino.ai/2026/openvino-workflow/running-inference/inference-devices-and-modes/npu-device.html)
  - [OpenVINO GenAI 推理指南](https://docs.openvino.ai/2026/openvino-workflow-generative/inference-with-genai.html)
  - [OpenVINO GenAI 在 NPU 上的推理](https://docs.openvino.ai/2026/openvino-workflow-generative/inference-with-genai/inference-with-genai-on-npu.html)
  - [OpenVINO Python API：`LLMPipeline`（2025 文档站；2026 站尚未收录该页）](https://docs.openvino.ai/2025/api/genai_api/_autosummary/openvino_genai.LLMPipeline.html)
  - [OpenVINO GenAI 官方仓库文档：性能指标（TTFT / TPOT / 吞吐）](https://openvinotoolkit.github.io/openvino.genai/docs/guides/performance-metrics)
  - [OpenVINO 动态 shape 支持](https://docs.openvino.ai/2026/openvino-workflow/running-inference/model-input-output/dynamic-shapes.html)
  - [OpenVINO 精度控制](https://docs.openvino.ai/2026/openvino-workflow/running-inference/optimize-inference/precision-control.html)
  - [OpenVINO 4-bit 权重量化](https://docs.openvino.ai/2026/openvino-workflow/model-optimization-guide/weight-compression/4-bit-weight-quantization.html)
  - [OpenVINO Intel NPU 配置指南](https://docs.openvino.ai/2026/get-started/install-openvino/configurations/configurations-intel-npu.html)
  - [OpenVINO pip 安装指南](https://docs.openvino.ai/2026/get-started/install-openvino/install-openvino-pip.html)
  - [OpenVINO GenAI 依赖安装](https://docs.openvino.ai/2026/get-started/install-openvino/configurations/genai-dependencies.html)
  - [OpenVINO 系统要求（支持矩阵）](https://docs.openvino.ai/2026/about-openvino/release-notes-openvino/system-requirements.html)
  - [OpenVINO 性能基准](https://docs.openvino.ai/2026/about-openvino/performance-benchmarks.html)
  - [PyPI：openvino 包（可查各 Python 版本的 wheel）](https://pypi.org/project/openvino/)
  - [PyPI：openvino-genai 包](https://pypi.org/project/openvino-genai/)
  - [PyTest 官方文档](https://docs.pytest.org/en/stable/)
  - [Requests 官方文档：代理（Proxies）](https://requests.readthedocs.io/en/latest/user/advanced/#proxies)

- 代码仓库与模型：
  - [OpenVINO GenAI GitHub 仓库](https://github.com/openvinotoolkit/openvino.genai)
  - [Ollama GitHub 仓库](https://github.com/ollama/ollama)
  - [llama.cpp `llama-server`（OpenAI 兼容 HTTP 服务）](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)
  - [Hugging Face：OpenVINO/Qwen2.5-1.5B-instruct-int4-ov（补充实验 1 所用的 IR 模型）](https://huggingface.co/OpenVINO/Qwen2.5-1.5B-instruct-int4-ov)
  - [Hugging Face：Qwen/Qwen3-8B（Ollama 侧的对比模型）](https://huggingface.co/Qwen/Qwen3-8B)
  - [Ollama 官方模型库：qwen3-coder:30b（架构、参数量与量化规格）](https://ollama.com/library/qwen3-coder:30b)
  - [Hugging Face：Qwen/Qwen3-Coder-30B-A3B-Instruct（MoE 结构与激活参数）](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct)
  - [Microsoft Foundry 模型目录：Qwen3-Coder-30B-A3B-Instruct（30.5B 总参 / 3.3B 激活 / 128 专家）](https://ai.azure.com/catalog/models/qwen--qwen3-coder-30b-a3b-instruct)

- 论文资料：
  - [Qwen2.5 Technical Report（arXiv:2412.15115）](https://arxiv.org/abs/2412.15115)
  - [Lessons from the Trenches on Reproducible Evaluation of Language Models（arXiv:2405.14782，lm-evaluation-harness 的评测实践总结）](https://arxiv.org/abs/2405.14782)
  - [Efficient Memory Management for Large Language Model Serving with PagedAttention（arXiv:2309.06180，vLLM / PagedAttention，SOSP 2023）](https://arxiv.org/abs/2309.06180)

- 问题追踪：
  - [GitHub Issue #34617：NPU 上 `compile_model` 因动态 shape 报错](https://github.com/openvinotoolkit/openvino/issues/34617)

- 视频资料：
  - 基于 Transformer 库的 LLM 部署演示：[YouTube 链接](https://www.youtube.com/watch?v=aHAmg_1q41M) / [Bilibili 链接](https://www.bilibili.com/video/BV1xNAiziEhP)

- 博客文章：
  - [[基于 node-llama-cpp 的 LLM 部署演示]]
  - [Qwen3 官方博客：思考模式与 `/no_think`](https://qwenlm.github.io/blog/qwen3/)
