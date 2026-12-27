import unittest
from copy import deepcopy

from native_workflow import native_nodes
from rules import extract


def clause(key, text, level="", topic="workflow", section="响应措施"):
    return dict(id=key, value=text, level=level, topic=topic, label="启动程序" if topic == "procedure" else "",
                section=section, group="", sources=[dict(location="第 23 页", quote=text)])


class NativeWorkflowTest(unittest.TestCase):
    def test_reporting_policy_is_not_a_trigger(self):
        item = clause("info", "根据有关火灾信息报告规定，各级森防指逐级、及时上报火灾信息。",
                      topic="report", section="5.4 信息报告")
        row = native_nodes(dict(items=[item]))[0]
        self.assertEqual(row["trigger"], "")
        self.assertEqual(row["owner"], "各级森防指")

    def test_explicit_chain_excludes_decision_and_deduplicates_report(self):
        items = [
            clause("daily", "州指挥部成员单位按照职能职责做好工作，并每日向办公室报送情况。", "Ⅳ级"),
            clause("decision", "由指挥长决定启动", "Ⅳ级", "procedure", "启动条件"),
            clause("third", "在Ⅳ级响应的基础上，加强以下应急措施：", "Ⅲ级"),
            clause("second", "在Ⅲ级响应基础上，采取以下措施：", "Ⅱ级"),
            clause("first", "在Ⅱ级响应基础上，采取以下应急措施：", "Ⅰ级"),
        ]
        items.append(dict(items[0], topic="report", id="duplicate"))
        before = deepcopy(items)
        daily, decision = native_nodes({"items": items})
        self.assertEqual(before, items)
        self.assertEqual(daily["scope"][0]["levels"], [4, 3, 2, 1])
        self.assertEqual(daily["stage"], "report")
        self.assertEqual(daily["owner"], "州指挥部成员单位")
        self.assertEqual(len(daily["evidence"]), 4)
        self.assertEqual(decision["scope"][0]["levels"], [4])
        self.assertFalse(decision["dispatchAllowed"])
        items[3]["review"] = "待核"
        self.assertEqual(native_nodes({"items": items})[0]["scope"][0]["levels"], [4, 3])

    def test_distinct_stages_and_branches(self):
        items = [clause(str(n), "依据原文执行", "", topic, section)
                 for n, (topic, section) in enumerate([
                     ("end", "启动条件调整"), ("end", "响应终止"), ("report", "工作总结"),
                     ("end", "临震应急结束"), ("workflow", "强有感地震事件 / 应急处置措施"),
                     ("workflow", "一般地震事件组织指挥与应急行动")])]
        nodes = native_nodes(dict(items=items, hazard="earthquake"))
        self.assertEqual([n["stage"] for n in nodes[:3]], ["start", "end", "review"])
        self.assertEqual([n["branch"] for n in nodes[3:]], ["临震", "强有感", "一般事件"])
        self.assertTrue(all(n["review"] and not n["dispatchAllowed"] for n in nodes))

    def test_immediate_report_keeps_shared_instruction_and_evidence(self):
        items = [clause("lead", "以下森林草原火灾信息由州森防指办公室立即向州委报告：", topic="report", section="信息报告"),
                 clause("condition", "（1）造成人员伤亡的森林草原火灾；", topic="report", section="信息报告")]
        _, node = native_nodes(dict(items=items))
        self.assertEqual(node["trigger"], "造成人员伤亡的森林草原火灾")
        self.assertEqual(node["owner"], "州森防指办公室")
        self.assertEqual(node["timing"]["literal"], "立即")
        self.assertEqual(len(node["evidence"]), 2)
        self.assertEqual(node["itemId"], "condition")

    def test_earthquake_parent_context_does_not_change_dispatch_fields(self):
        page = ("第 38 页", ["6.2 强有感地震事件", "6.2.1 强有感地震事件应急管理",
                            "核实相关影响。", "6.2.2 应急处置措施", "（1）组织开展现场调查。"], "", [])
        hazard, _, items, _ = extract("地震应急预案", [page])
        row = next(i for i in items if i["topic"] == "workflow")
        self.assertEqual(row["section"], "6.2.2 应急处置措施")
        self.assertEqual(row["review"], "")
        self.assertIs(row["dispatchAllowed"], False)
        self.assertEqual(native_nodes(dict(items=items, hazard=hazard))[0]["branch"], "强有感")

    def test_special_source_is_never_fanned_out_to_regular_levels(self):
        page = ("第 38 页", ["4.1 一级响应", "组织开展现场救援。", "4.2 二级响应", "组织现场处置。",
                            "6.2 强有感地震事件", "6.2.1 强有感地震事件应急管理",
                            "核实相关影响。", "6.2.2 应急处置措施", "调集州消防救援支队。",
                            "7.1 力量调度", "调集社会救援队伍。"], "", [])
        hazard, levels, items, _ = extract("地震应急预案", [page])
        special = [i for i in items if i["section"].startswith("6.2.2")]
        self.assertEqual({i["label"] for i in special}, {"救援处置", "力量内容", "队伍类型"})
        self.assertTrue(all(not i["level"] and not i["inherited"] and not i["dispatchAllowed"]
                            and i["branchHeading"] == "强有感地震事件" for i in special))
        normal = [i for i in items if i["section"].startswith("7.1")]
        self.assertEqual({i["level"] for i in normal}, set(levels))
        self.assertTrue(all(i["inherited"] and i.get("dispatchAllowed", True) for i in normal))
        self.assertEqual(native_nodes(dict(items=items, hazard=hazard))[0]["branch"], "强有感")

    def test_parent_specialty_also_protects_nested_grade_criteria(self):
        page = ("第 2 页", ["3.1 汛前准备", "3.1.1 二级响应", "3.1.1.1 启动条件", "发生重大事故。"], "", [])
        _, _, items, _ = extract("防汛抗旱预案", [page])
        criterion = next(row for row in items if row["topic"] == "criteria")
        self.assertEqual(criterion["branchHeading"], "汛前准备")
        self.assertFalse(criterion["dispatchAllowed"])

    def test_special_response_measures_cannot_extend_regular_scope(self):
        normal = clause("normal", "州指挥部办公室负责现场协调。", "Ⅳ级")
        special = clause("special", "在Ⅳ级响应的基础上，加强以下应急措施：", "Ⅲ级")
        special["branchHeading"] = "预警行动"
        node = native_nodes(dict(items=[normal, special]))[0]
        self.assertEqual(node["scope"][0]["levels"], [4])
