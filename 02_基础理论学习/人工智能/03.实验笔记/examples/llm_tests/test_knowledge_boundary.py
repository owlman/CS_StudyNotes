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
