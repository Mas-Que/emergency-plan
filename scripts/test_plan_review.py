"""Cross-hazard review must not turn clues into authority or executable conditions."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from extract import run
from frontend_view import build
from plan_review import annotate, markdown_review


def preview(title, *lines, table=False):
    pages = [(f"网页第 {idx} 段" + ("（表格）" if table else ""), [line], None, [])
             for idx, line in enumerate(lines, 1)]
    data = json.loads(run(None, "html", title, pages=pages))
    data["webSource"] = {"title": title}
    old = deepcopy(data)
    annotate(pages, data)
    assert {key: data[key] for key in old} == old
    return data


class PlanReviewTest(unittest.TestCase):
    def test_level_and_issuer_do_not_come_from_cross_references(self):
        samples = [
            ("国家低温雨雪冰冻灾害应急预案", "国家级", "低温雨雪冰冻"),
            ("某自治区自然灾害救助应急预案", "省级", "自然灾害救助"),
            ("北京市城市轨道交通运营突发事件应急预案", "省级", "轨道交通"),
            ("某自治州农业自然灾害应急预案", "州级", "农业灾害"),
            ("某市城市供热突发事件应急预案", "市级", "供热"),
            ("某市某区天然气长输管道事故应急预案", "县级", "油气管道"),
            ("某县红河镇山洪灾害防御预案", "乡镇级", "山洪"),
            ("某区长江街道城市内涝应急预案", "乡镇级", "内涝"),
            ("某镇青溪村（社区）突发事件总体应急预案", "村社级", "总体"),
            ("某县中心小学防台风预案", "单位级", "台风"),
            ("某省风暴潮灾害应急预案", "省级", "风暴潮"),
            ("某市渔业船舶水上突发事件应急预案", "市级", "渔业船舶"),
        ]
        for title, level, subject in samples:
            with self.subTest(title=title):
                p = preview("关于印发《"+title+"》的通知", "编制依据", "依据《国家地震应急预案》。")["planProfile"]
                self.assertEqual(p["tier"], level)
                self.assertIn(subject, p["topics"])
                self.assertNotIn("地震", p["topics"])
                self.assertTrue(p["reviewRequired"])
        p = preview("甲县农业农村局关于印发《甲县农业防汛防台抗旱应急预案》的通知",
                    "本预案适用于本县。")["planProfile"]
        self.assertEqual(p["tier"], "县级")
        self.assertTrue({"防汛", "台风", "干旱"} <= set(p["topics"]))

    def test_organizing_is_not_deciding_and_reporting_is_not_starting(self):
        data = preview("甲镇防汛应急预案", "县防指启动一级响应后，镇防指按照要求转移群众。",
                       "镇防指建议启动二级响应。", "经镇防指批准启动三级响应。",
                       "镇政府不启动四级响应。", "四级响应由镇防指组织实施。",
                       "事发后镇政府向县政府报告情况。")
        review = data["responseReview"]
        self.assertEqual(review["decisionCandidates"], ["Ⅲ级"])
        self.assertNotIn("Ⅰ级", review["localCandidates"])
        self.assertIn("Ⅰ级", review["otherCandidates"])
        self.assertIn("Ⅳ级", review["implementationCandidates"])
        self.assertNotIn("Ⅱ级", review["localCandidates"])
        self.assertTrue(any(c["kind"] == "建议或请示" for c in review["signals"]))
        self.assertTrue(all(not c["dispatchAllowed"] for c in data["actionReview"]["actions"]))

    def test_separate_warning_event_count_named_and_ungraded(self):
        examples = [
            ("预警分为红色、橙色、黄色、蓝色四级。", "unknown"),
            ("灾害分为特别重大、重大、较大、一般四级。", "unknown"),
            ("本预案设四个响应级别。", "countOnly"),
            ("市级应急响应分为四级。", "countOnly"),
            ("本预案应急响应不分等级。", "ungraded"),
            ("应急响应分为加强响应、常规响应两档。", "named"),
        ]
        for line, kind in examples:
            with self.subTest(line=line):
                result = preview("某市城市供热应急预案", line)["responseReview"]
                self.assertEqual(result["structure"], kind)
                self.assertEqual(result["localCandidates"], [])
        review = preview("某镇防洪预案", "本镇应急响应由高到低分为Ⅰ级、Ⅱ级、Ⅲ级。",
                         "预警响应分为一、二、三、四级。")["responseReview"]
        self.assertEqual(review["localCandidates"], ["Ⅰ级", "Ⅱ级", "Ⅲ级"])
        self.assertEqual(review["decisionCandidates"], [])

    def test_sources_and_stage_boundaries(self):
        raw = "事发地街道办事处立即转移群众；区应急局组织会商，区政府决定启动Ⅱ级应急响应。"
        rows = [raw, "区政府收到报告后，向市政府报告进展。", "区政府宣布终止应急响应。",
                "响应终止后，区应急局开展调查评估。", "预警解除后继续巡查。"]
        review = preview("甲市乙区内涝应急预案", *rows)["actionReview"]
        acts = review["actions"]
        self.assertTrue({"meet", "start", "end", "review", "report", "dispatch"} <= {a["stage"] for a in acts})
        self.assertEqual(len([a for a in acts if a["stage"] == "end"]), 1)
        for a in acts:
            self.assertIn(a["text"], rows[int(a["location"].split()[1])-1])
            self.assertTrue(a["reviewRequired"])
        self.assertEqual(len({a["id"] for a in acts}), len(acts))

    def test_evidence_preserves_units_and_boundaries_without_execution(self):
        data = preview("乙市城市供热应急预案", "启动条件", "停热面积达到20万平方米且持续12小时以上，或影响用户超过5000户。",
                       "值班员在接报后30分钟内上报市政府。")
        facts = data["indicatorReview"]
        self.assertTrue({"达到20万平方米", "12小时以上", "超过5000户"} <= {f["literal"] for f in facts})
        self.assertFalse(any("30分钟" in f["literal"] for f in facts))
        for f in facts:
            self.assertIn(f["literal"], f["quote"])
            self.assertFalse("expression" in f or "operator" in f)

    def test_table_and_untrusted_markdown(self):
        table = preview("某县供水预案", "县政府决定启动一级响应。水位超过10米。", table=True)
        self.assertFalse(table["responseReview"]["localCandidates"])
        self.assertFalse(table["actionReview"]["actions"])
        self.assertFalse(table["indicatorReview"])
        dummy_number = "139" + "0" * 8
        raw = preview("某县供水预案", f"县政府报告情况，联系方式为{dummy_number}。", "县政府立即组织救援<img src=x>。")
        text = markdown_review(raw)
        self.assertNotIn(dummy_number, text)
        self.assertNotIn("<img", text)
        self.assertIn("待核", text)

    def test_one_file_end_to_end(self):
        with TemporaryDirectory() as td:
            doc = Path(td)/"a.html"
            doc.write_text("<title>某街道防汛预案</title><p>一、总则</p><p>" + "预案用于防汛应急处置。" * 82 +
                           "</p><p>应急响应</p><p>街道办事处决定启动二级响应。</p>", encoding="utf-8")
            data = build(doc)
            self.assertEqual(data["planProfile"]["tier"], "乡镇级")
            self.assertEqual(data["responseReview"]["decisionCandidates"], ["Ⅱ级"])
            self.assertEqual(data["ruleVersion"], "1.5.1")
            self.assertTrue(data["readOnly"] and data["preview_only"])
            self.assertTrue(data["actionReview"]["reviewRequired"])

    def test_comparisons_and_compound_units(self):
        rows = ["降雨量不大于30mm，阵风不大于160km/h。", "流量超过 10000m3/s，或流量不低于20 m³/s。",
                "影响3 0人以下，直接损失在2 000万元以上。", "温度小于等于-2℃，积水不小于50厘米。",
                "AQI不超过150，水位>=4.2米，风速不大于30米/秒。", "污水排量超过38m3/day。"]
        facts = preview("某省防汛预案", *rows)["indicatorReview"]
        self.assertEqual([f["literal"] for f in facts],
                         ["不大于30mm", "不大于160km/h", "超过 10000m3/s", "不低于20 m³/s",
                          "3 0人以下", "2 000万元以上", "小于等于-2℃", "不小于50厘米", "AQI不超过150",
                          ">=4.2米", "不大于30米/秒"])
        for f in facts:
            self.assertIn(f["literal"], f["quote"])

    def test_wraps_do_not_cross_pages_columns_or_list_items(self):
        pages = [("第 1 页", ["发生洪涝灾害直接经济损失达到2000", "万元以上，由启动响应的政府终止应急响应。",
                            "出现受影响区域经济损失10万元以上，影响人口超过50"], None, []),
                 ("第 2 页", ["人以上时。", "受影响人员超过30      人。", "直接经济损失达到1500",
                             "（二）万元以上。"], None, [])]
        data = json.loads(run(None, "pdf", "某县防汛预案", pages=pages))
        annotate(pages, data)
        item = data["indicatorReview"][0]
        self.assertEqual((item["line"], item["endLine"], item["literal"]), (1, 2, "达到2000\n万元以上"))
        self.assertEqual([f["literal"] for f in data["indicatorReview"]], ["达到2000\n万元以上", "10万元以上"])
        self.assertEqual([c["stage"] for c in data["actionReview"]["actions"]], ["end"])

    def test_no_approval_from_termination_recommendation_or_other_duties(self):
        data = preview("某市防台风应急预案", "市防指批准终止市级Ⅰ级响应。",
                       "市政府逐级提请上级人民政府按照有关工作程序结合当地受灾实际情况启动市级Ⅱ级应急响应。",
                       "Ⅲ级响应由市应急局负责信息报送。", "市政府不得启动Ⅳ级响应。",
                       "由启动Ⅴ级响应的机构决定终止应急响应。", "其他需要启动应急响应的情形。")
        review = data["responseReview"]
        self.assertEqual(review["localCandidates"], [])
        self.assertEqual(review["decisionCandidates"], [])
        self.assertTrue(any(c["kind"]=="终止线索" for c in review["signals"]))
        self.assertTrue(any(c["kind"]=="建议或请示" for c in review["signals"]))
        actions = data["actionReview"]["actions"]
        self.assertEqual(len([a for a in actions if a["stage"]=="end"]), 2)
        self.assertEqual([a["role"] for a in actions if a["stage"]=="start"], ["建议或请示"])

    def test_approval_titles_and_conditions_are_kept(self):
        data = preview("某市防汛应急预案",
                       "Ⅲ级响应由市应急指挥机构办公室主任批准启动，Ⅱ级响应由市应急指挥机构指挥长或者市应急委主任、副主任批准启动，Ⅰ级响应由市主要领导同志批准启动。",
                       "在省政府尚未启动Ⅰ级响应前，市发展改革委报请市政府启动Ⅳ级响应。",
                       "市应急局在接报后30分钟内向省政府报告。")
        r = data["responseReview"]
        self.assertEqual(r["decisionCandidates"], ["Ⅰ级", "Ⅱ级", "Ⅲ级"])
        self.assertEqual({c["subject"] for c in r["clues"] if c["kind"]=="决定或批准"},
                         {"市应急指挥机构办公室主任", "市应急指挥机构指挥长或者市应急委主任、副主任", "市主要领导同志"})
        actions = data["actionReview"]["actions"]
        a = next(a for a in actions if "报请" in a["text"])
        self.assertEqual(a["trigger"], "在省政府尚未启动Ⅰ级响应前")
        self.assertEqual(a["owner"], "市发展改革委")
        self.assertEqual(a["role"], "建议或请示")
        b = next(a for a in actions if a["stage"] == "report")
        self.assertEqual(b["timing"]["anchor"], "接报后")

    def test_unsupported_rank_is_not_silently_truncated(self):
        r = preview("某市防汛预案", "市级响应分为Ⅰ级、Ⅱ级、Ⅲ级、Ⅳ级、Ⅴ级、Ⅵ级。",
                    "市政府启动Ⅵ级响应。")["responseReview"]
        self.assertIn("other", r["observedForms"])
        self.assertEqual(r["localCandidates"], [])
        self.assertIn("超出", r["signals"][0]["kind"])

    def test_rank_alignment_requires_explicit_parallel_and_equal_lists(self):
        seq = "农业农村部、省级、地（市）和县级渔业应急领导小组决定启动渔业水上突发事件Ⅰ级、Ⅱ级、Ⅲ级、Ⅳ级响应。"
        r = preview("某市渔业船舶水上突发事件应急预案", "分别由"+seq)["responseReview"]
        self.assertEqual(r["localCandidates"], ["Ⅲ级"])
        self.assertEqual(r["otherCandidates"], ["Ⅰ级", "Ⅱ级", "Ⅳ级"])
        self.assertFalse(r["decisionCandidates"])
        for text in ("由"+seq, "分别由"+seq.replace("、地（市）", ""), "分别由"+seq.replace("决定", "建议")):
            with self.subTest(text=text):
                r = preview("某市渔业船舶水上突发事件应急预案", text)["responseReview"]
                self.assertFalse(r["localCandidates"])

    def test_authorization_phases_and_nonexecutive_implementation(self):
        r = preview("某区供水应急预案", "启动一级、二级响应，由市政府负责领导组织应对工作。",
                    "三级响应由区发展改革委会同有关部门研判后，报请区政府批准决定启动。",
                    "当启动四级响应时，由区政府提请决定，应急响应命令由区指挥部签发。",
                    "应急响应结束后，由区指挥部批准发放救助金。")["responseReview"]
        self.assertEqual(r["localCandidates"], ["Ⅲ级", "Ⅳ级"])
        self.assertEqual(r["otherCandidates"], ["Ⅰ级", "Ⅱ级"])
        self.assertFalse(r["decisionCandidates"])
        self.assertEqual(r["approvalChainCandidates"], ["Ⅲ级", "Ⅳ级"])
        data = preview("某市供水应急预案", "一级、二级响应由市政府成立市应急指挥部。",
                       "当预警解除信息发布后，应急响应同步终止。")
        self.assertEqual(data["responseReview"]["implementationCandidates"], ["Ⅰ级","Ⅱ级"])
        end = data["actionReview"]["actions"][-1]
        self.assertEqual(end["text"], "当预警解除信息发布后，应急响应同步终止")
        self.assertEqual(end["stage"], "end")

    def test_register_nonlocal_decisions_and_conditional_references_without_transfer(self):
        r = preview("国家地震应急预案", "国家地震灾害应急响应分为一级、二级、三级、四级。",
                    "国务院直接决定启动一级应急响应。", "下级政府建议启动三级应急响应。")["responseReview"]
        self.assertEqual(r["localCandidates"], ["Ⅰ级","Ⅱ级","Ⅲ级","Ⅳ级"])
        self.assertEqual(r["decisionCandidates"], ["Ⅰ级"])
        r = preview("某镇防洪应急预案", "镇防指启动相应的Ⅲ级应急响应。",
                    "乡镇在上级指导下组织抢险。", "下级应急指挥部启动Ⅰ级响应。",
                    "应急响应命令模板为《关于启动X级应急响应的命令》。")["responseReview"]
        self.assertEqual(r["localCandidates"], ["Ⅲ级"])
        self.assertNotIn("other", r["observedForms"])

    def test_tier_checks_for_grassroots_and_administrative_scopes(self):
        for title,tier,word in [("丙县乙镇青石村山洪灾害防御预案","村社级","村"),
                                ("甲市乙区丙街道青河社区消防应急预案","村社级","社区"),
                                ("乙区中心小学地震应急预案","单位级","单位"),
                                ("甲市乙区教育系统防汛预案","县级","属地"),
                                ("甲省城市轨道交通运营突发事件应急预案","省级","省")]:
            with self.subTest(title=title):
                p = preview(title, "依据国家总体应急预案。")["planProfile"]
                self.assertEqual(p["tier"], tier)
                self.assertIn(word, p["tierCheck"])

    def test_missing_authority_and_source_location_are_visible(self):
        d = preview("某县地震应急预案", "县级响应分为一级、二级、三级。",
                    "市政府决定启动一级响应。", "县指挥部宣布启动二级响应。",
                    "三级响应由县政府批准启动。", "地震发生后，县政府立即向市政府报告。")
        r = d["responseReview"]
        self.assertEqual(r["unconfirmedDecision"], ["Ⅰ级","Ⅱ级"])
        self.assertEqual(r["sharedOrConflicting"], ["Ⅰ级"])
        text=markdown_review(d)
        self.assertIn("本级决定依据待补", text)
        self.assertIn("网页标题", text)
        self.assertIn("Ⅲ级",text)

    def test_timing_and_warning_labels_use_the_full_original_phrase(self):
        r = preview("某县山洪灾害防御预案", "黄色预警对应三级应急响应，橙色预警对应二级应急响应。",
                    "县应急局在接报后3 0分钟内向市政府报告。", "办公室在2小时内向县政府续报。",
                    "未达到10毫米时，不启动一级响应。")
        self.assertEqual(r["responseReview"]["localCandidates"], [])
        self.assertTrue(any(x["kind"]=="预警与响应对应" for x in r["responseReview"]["signals"]))
        report=next(x for x in r["actionReview"]["actions"] if "3 0分钟" in x["text"])
        self.assertEqual(report["timing"]["literal"],"3 0分钟内")
        self.assertNotEqual(report["timing"].get("value"),0)
        self.assertIn("未达到10毫米",[x['literal'] for x in r['indicatorReview']])
        self.assertFalse(any(x['stage']=='start' for x in r['actionReview']['actions']))

    def test_grade_sets_ignore_bullet_numbers_prior_warnings_and_false_counts(self):
        r = preview("甲县滑坡应急预案", "本县应急响应分为三个等级。", "3.2.1  Ⅲ级应急响应。",
                    "预警信号分为红色、橙色、黄色、蓝色。", "县级应急响应分为三级，一级响应级别最高。")["responseReview"]
        self.assertFalse(r["localCandidates"])
        self.assertIn("countOnly",r["observedForms"])
        self.assertTrue(any(s["levels"]==["Ⅲ级"] for s in r["signals"]))

    def test_domain_quantities_and_range_endpoints(self):
        data = preview("某州地震预案", "甲地发生5.0—5.9级地震，或乙地发生6.0级以上地震。",
                       "当地震中烈度为Ⅷ度以上时。", "启动第2级响应，发布3级预警。",
                       "影响3个县（市）或以上的通信服务。", "森林火灾已持续6小时尚未得到控制。",
                       "由县级政府在接报后2小时内报告。")
        facts = data["indicatorReview"]
        self.assertEqual([f["literal"] for f in facts],
                         ["5.0—5.9级", "6.0级以上", "Ⅷ度以上", "3个县（市）或以上", "6小时"])
        self.assertEqual(facts[-2]["connectors"], [])
        for f in facts:
            self.assertIn(f["literal"],f["quote"])

    def test_heading_ranges_counts_and_multiple_topics(self):
        r=preview("某州防汛抗旱应急预案", "州级防汛抗旱应急响应由高到低分为一、二、三、四级。",
                  "防台风分为初级（Ⅲ级）、中级（Ⅱ级）和高级（Ⅰ级）三个等级，抗旱分为四个等级。")["responseReview"]
        self.assertEqual(r["localCandidates"],["Ⅰ级","Ⅱ级","Ⅲ级","Ⅳ级"])
        self.assertTrue(any(c["kind"]=="专项分支级数" for c in r["signals"]))
        for rows in (("本县防汛应急响应分为Ⅳ级至Ⅰ级。",),("本县应急响应分为六个等级。",)):
            data=preview("某县防汛预案", *rows)["responseReview"]
            self.assertFalse(data["localCandidates"])
        r=preview("某县防汛预案","本县防汛应急响应分为四级（Ⅰ、Ⅱ、Ⅲ、Ⅳ级）。")["responseReview"]
        self.assertEqual(r["localCandidates"],["Ⅰ级","Ⅱ级","Ⅲ级","Ⅳ级"])
        r=preview("某州通信保障预案","对照预警分级，设定Ⅰ级、Ⅱ级、Ⅲ级、Ⅳ级四个响应等级。",
                  "Ⅰ级、Ⅱ级响应由领导小组负责组织实施。")["responseReview"]
        self.assertEqual(r["unassignedCandidates"],["Ⅰ级","Ⅱ级","Ⅲ级","Ⅳ级"])
        self.assertFalse(r["decisionCandidates"])
        self.assertFalse(r["localCandidates"])

    def test_requests_prior_to_measures_are_separate_from_authority(self):
        d=preview("某省轨道交通运营突发事件应急预案", "启动三级、四级应急响应，由事发地城市人民政府负责应对工作。",
                  "经省指挥部办公室报请省指挥部同意后，启动Ⅱ级、Ⅰ级应急响应措施。")
        r=d["responseReview"]
        self.assertEqual(r["otherCandidates"],["Ⅲ级","Ⅳ级"])
        self.assertEqual(r["approvalChainCandidates"],["Ⅰ级","Ⅱ级"])
        self.assertFalse(r["decisionCandidates"])
        r=preview("某县地质灾害预案","经市政府批准，县指挥部启动二级响应。",
                  "县政府接到省指挥部启动Ⅰ级响应的通知后，县防指立即组织转移。")
        self.assertEqual(r["responseReview"]["decisionCandidates"],[])
        self.assertEqual(r["responseReview"]["localCandidates"],["Ⅱ级"])
        self.assertEqual(r["responseReview"]["otherCandidates"],["Ⅰ级","Ⅱ级"])
        starts = [a for a in r["actionReview"]["actions"] if a["stage"]=="start"]
        self.assertEqual(len(starts),1)
        self.assertEqual(starts[0]["owner"],"县指挥部")

    def test_grassroots_full_articles_and_incomplete_notices(self):
        with TemporaryDirectory() as temp:
            source = Path(temp)/"sample.html"
            start = "<title>乙县青石镇东风村2025年山洪灾害防御预案</title>"
            body = ("<p>一、基本情况</p><p>" + "本村防御工作按预案执行，核查受影响区域和需要帮助的对象。" * 32 +
                    "</p><p>二、预警与响应</p><p>通信中断时，村委会派人直接前往责任网格。</p>"
                    "<p>三、人员转移安置</p><p>四、信息反馈</p><p>村委会收集人员安置情况并上报。</p>")
            source.write_text(start+body,encoding="utf-8")
            d = build(source)
            self.assertEqual(d["planProfile"]["tier"],"村社级")
            self.assertFalse(d["responseReview"]["localCandidates"])
            self.assertTrue({"dispatch","report"} <= {a["stage"] for a in d["actionReview"]["actions"]})
            for bad in (start+"<p>预警与响应</p>详见附件",start+body.replace("人员转移安置","历史记录").replace("信息反馈","编制方法"),
                        start.replace("预案","预案政策解读")+body):
                source.write_text(bad,encoding="utf-8")
                with self.assertRaises(ValueError):
                    build(source)

    def test_prior_request_does_not_combine_proposer_and_consenting_authority(self):
        d=preview("某省轨道交通应急预案", "经省指挥部办公室报请省指挥部同意后，启动二级应急响应措施。",
                  "县政府接到省政府决定启动一级响应的通知，立即派出工作组。")
        actors=[c["subject"] for c in d["responseReview"]["clues"] if c["kind"]=="报批环节"]
        self.assertEqual(actors,["省指挥部"])
        self.assertTrue(any(c["subject"]=="省指挥部办公室" and c["kind"]=="建议或请示"
                            for c in d["responseReview"]["signals"]))
        self.assertFalse(d["responseReview"]["decisionCandidates"])

    def test_external_hazard_link_is_not_local_activation(self):
        data=preview("某街道防汛防台抗旱预案", "街道防指决定启动防台风三级应急响应。",
                     "事件分级，以市防指启动抗旱Ⅳ级、Ⅲ级、Ⅱ级、Ⅰ级时分别对应Ⅳ级、Ⅲ级、Ⅱ级、Ⅰ级事件。")
        r=data['responseReview']
        self.assertEqual(r['localCandidates'],['Ⅲ级'])
        self.assertFalse(r['otherCandidates'])
        link=next(s for s in r['signals'] if s['kind']=="启动与事件对应")
        self.assertEqual((link['subject'],link['relation']),('市防指','其他层级'))
        self.assertEqual(len(link["levels"]),4)
        text=markdown_review(data)
        self.assertIn("分级核对",text)
        self.assertIn("单独核对",text)

    def test_outputs_must_be_distinct_and_reviewed_input_is_protected(self):
        from subprocess import run as process
        import sys
        with TemporaryDirectory() as temp:
            here=Path(temp)
            source,output,review=here/'article.html',here/'auto.json',here/'check.md'
            original="<title>甲区供水应急预案</title><p>一、总则</p><p>"+"根据预案组织应急处置。"*85+"</p><p>区政府决定启动二级响应。</p>"
            source.write_text(original,encoding="utf-8")
            cli=[sys.executable,"-B",str(Path(__file__).with_name('frontend_view.py')),str(source)]
            for args in (["--output",str(output),"--review-markdown",str(source)],
                         ["--output",str(output),"--review-markdown",str(output)],
                         [str(here/'package.json'),"--output",str(output),"--review-markdown",str(review)]):
                self.assertEqual(process(cli+args,capture_output=True).returncode,2)
                self.assertFalse(output.exists() or review.exists())
            self.assertEqual(source.read_text(encoding="utf-8"),original)
            result=process(cli+["--output",str(output),"--review-markdown",str(review)],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            d=json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(review.read_text(encoding='utf-8'), markdown_review(d))

    def test_joint_decision_and_appointment_restrictions_remain_intact(self):
        cases = [("某市救助预案", "市委、市政府"), ("国家防汛应急预案","党中央、国务院"),
                 ("国家防汛应急预案","担任某部门主要负责同志的国家防汛指挥部副总指挥"),
                 ("国家救助应急预案","国家减灾委员会副主任（某部门主要负责同志）")]
        from plan_profile import clean
        for title,actor in cases:
            with self.subTest(actor=actor):
                r=preview(title,"由"+actor+"直接决定启动一级响应。")["responseReview"]
                subjects=[c["subject"] for c in r["clues"] if c["kind"]=="决定或批准"]
                self.assertEqual(subjects,[clean(actor)])
                self.assertEqual(r["decisionCandidates"],["Ⅰ级"])

    def test_both_units_and_gate_are_complete(self):
        data=preview("某市气象灾害应急预案", "预计风速达到24.5m/s～32.6m/s，降雨量20毫米至30毫米。",
                     "发生重大事件，在省政府尚未启动一级应急响应前，市政府启动有关专项应急预案。")
        self.assertEqual([x["literal"] for x in data["indicatorReview"]],["达到24.5m/s～32.6m/s","20毫米至30毫米"])
        starts=[a for a in data["actionReview"]["actions"] if a["stage"]=="start"]
        self.assertEqual(len(starts),1)
        self.assertEqual(starts[0]["trigger"],"发生重大事件，在省政府尚未启动一级应急响应前")

    def test_conditional_start_and_statistical_reporting(self):
        data=preview("某市气象灾害应急预案", "其他需要启动本预案的情形。", "市指挥部认为有必要启动本预案。",
                     "做好受灾人员的补助、抚慰、抚恤和安置工作。", "负责动态、险情、人员转移等信息收集汇总。",
                     "有关部门视情启动部门应急预案。", "应急办提出启动一级应急响应建议，由应急领导小组组长决\n定启动一级应急响应。",
                     "启动权限：根据县政府提出的救援请求，由市\n指挥部办公室决定启动Ⅳ级应急响应。")
        acts=data["actionReview"]["actions"]
        self.assertFalse(any("必要" in a["text"] or "需要启动" in a["text"] for a in acts))
        self.assertEqual(next(a for a in acts if "抚恤" in a["text"])["stage"],"review")
        self.assertEqual(next(a for a in acts if "收集" in a["text"])["stage"],"report")
        self.assertEqual(next(a for a in acts if "视情" in a["text"])["role"],"视情启动")
        self.assertEqual(next(a for a in acts if "组长" in a["text"])["owner"],"应急领导小组组长")
        self.assertEqual(next(a for a in acts if "Ⅳ" in a["text"])["role"],"决定或批准")

    def test_affected_village_and_town_command_require_both_kinds_of_evidence(self):
        title = "甲县甲镇石桥村滑坡防灾预案"
        command = "成立甲镇地质灾害应急指挥部，由镇长担任指挥长。"
        activation = "出现危急状况时，镇地质灾害应急指挥部应根据实际情况，及时启动应急预案。"
        p = preview(title,command,activation)["planProfile"]
        self.assertEqual(p["tier"], "乡镇级")
        self.assertTrue({command,activation} <= {r["quote"] for r in p["evidence"]})
        self.assertTrue(p["warnings"])
        for lines in ((command,), ("镇防指启动一级响应后，本村组织清点人数。",)):
            self.assertEqual(preview(title,*lines)["planProfile"]["tier"],"村社级")
        p = preview(title,command,activation,"本预案由村委会启动。")["planProfile"]
        self.assertFalse(p["tier"])

    def test_role_is_read_from_the_relevant_clause(self):
        d=preview("某市沙尘暴预案","一般突发灾害由事发县区决定启动应急响应。",
                  "当满足响应终止条件时，市生态环境局提出应急响应终止建议，报市政府批准，由新闻组向社会发布应急响应终止信息。",
                  "应急指挥部报经领导同意，由办公室解除预警信号，应急响应同时终止。")
        acts=d['actionReview']['actions']
        self.assertEqual(acts[0]['owner'],'事发县区')
        self.assertEqual(acts[1]['role'],'建议或请示')
        self.assertEqual(acts[1]['owner'],'市生态环境局')
        self.assertFalse(acts[2]['owner'])
        self.assertNotEqual(acts[2]['role'],'决定或批准')

    def test_replay_rejects_changed_and_duplicate_normalized_text(self):
        from benchmark_plans import replay
        import hashlib
        with TemporaryDirectory() as temp:
            root=Path(temp)
            file=root/"article"
            file.write_text("<title>某镇防汛预案</title><p>一、总则</p><p>"+"预案用于防汛应急处置。"*84+"</p>",encoding="utf-8")
            row=dict(id="article",kind="html",url="https://example.gov.cn/article",level="township",
                     split="dev",sha256=hashlib.sha256(file.read_bytes()).hexdigest(),textSha256="1"*64)
            with self.assertRaisesRegex(ValueError,"正文摘要不一致"):
                replay([row],root)
            with self.assertRaisesRegex(ValueError,"正文重复"):
                replay([row,dict(row,id="mirror",sha256="2"*64)],root)

    def test_institutional_cover_takes_precedence_over_a_cited_title(self):
        for company in ("甲市清源工业有限公司","青田风电（中国）有限公司"):
            pages=[("第 1 页",["预案编号：001",company,"突发环境事件应急预案",company],None,[]),
                   ("第 2 页",["为认真贯彻《国家突发环境事件应急预案》制定本方案。"],None,[])]
            d=json.loads(run(None,"pdf","文档.pdf",pages=pages))
            d["metadata"]["planName"]="国家突发环境事件应急预案"
            annotate(pages,d)
            p=d["planProfile"]
            self.assertEqual(p['tier'],"单位级")
            self.assertEqual([v["line"] for v in p["evidence"]],[2,3])
            self.assertNotIn('国家',p['title'])

    def test_generic_title_uses_an_explicit_scope_and_does_not_copy_upstream_title(self):
        r=preview("应急预案 - 甲市政府", "根据《某省地震应急预案》，制定本预案。",
                  "1.3.1 本预案适用于甲市行政区域内发生的文化和旅游突发事件。")
        self.assertEqual(r['planProfile']['tier'],"市级")
        self.assertEqual(r['planProfile']['tierBasis'],"适用范围")
        self.assertEqual(r['planProfile']['topics'],["旅游"])
        r=preview("某市防风应急预案","本预案适用登陆或影响我市的热带气旋（含台风）。")
        self.assertIn("台风",r['planProfile']['topics'])
        r=preview("某县地震应急预案","本预案适用于全县的地震灾害，地震诱发火灾的另行处置。")
        self.assertEqual(r['planProfile']['topics'],["地震"])

    def test_city_county_ambiguity_never_means_county_by_default(self):
        r=preview("甲市供热专项应急预案","各镇政府、街道办事处负责辖区供热应急工作。",
                  "由各镇政府、街道办事处核实影响情况。","市政府决定启动三级响应。")
        p=r["planProfile"]
        self.assertFalse(p["tier"])
        self.assertEqual(p["tierAlternatives"],["市级","县级"])
        self.assertEqual(r["responseReview"]["localCandidates"],["Ⅲ级"])
        r=preview("甲市供热专项应急预案","各镇政府、街道办事处负责辖区供热应急工作。",
                  "请各镇政府迅速核实情况。","各县（市、区）政府组织实施。")
        self.assertEqual(r["planProfile"]["tier"],"市级")

    def test_specialized_notification_and_early_reports(self):
        d=preview("乙县防台风预案","防台办公室发出防台工作通知。","及时向所属园区汇报情况。")
        self.assertEqual([a["stage"] for a in d["actionReview"]["actions"]],["dispatch","report"])

    def test_company_declaration_survives_one_layout_blank_without_guessing_by_count(self):
        pages=[("第 1 页",["甲市供水有限公司","突发环境事件应急预案"],None,[]),
               ("第 2 页",["根据事故影响范围，本公司应急响应","","分为一级响应、二级响应、三级响应。"],None,[])]
        d=json.loads(run(None,"pdf","企业.pdf",pages=pages))
        annotate(pages,d)
        r=d["responseReview"]
        self.assertEqual(r["localCandidates"],["Ⅰ级","Ⅱ级","Ⅲ级"])
        self.assertEqual(r["decisionCandidates"],[])
        self.assertEqual((r["clues"][0]["line"],r["clues"][0]["endLine"]),(1,3))
        self.assertEqual(r["clues"][0]["quote"],"\n".join(pages[1][1]))
        r=preview("甲市供水有限公司应急预案","本公司在一般事件中分四级进行响应。")["responseReview"]
        self.assertFalse(r["localCandidates"])
        self.assertEqual(r["structure"],"countOnly")
        r=preview("甲市生产安全应急预案","本公司应急响应分为一、二、三级。")["responseReview"]
        self.assertFalse(r["localCandidates"])

    def test_mixed_authorities_are_never_resolved_to_the_first_only(self):
        r=preview("某省防汛应急预案","由省政府和市政府共同决定启动Ⅰ级响应。")["responseReview"]
        self.assertFalse(r["decisionCandidates"])
        self.assertFalse(r["localCandidates"])

    def test_official_city_index_distinguishes_names_without_granting_power(self):
        for name,expected in [("北京市","省级"),("马鞍山市","市级"),("鞍山市","市级"),
                              ("眉山市","市级"),("峨眉山市","县级"),("都江堰市","县级")]:
            with self.subTest(name=name):
                d=preview(name+"地震应急预案","各镇政府组织巡查。","各镇政府上报信息。","市政府决定启动三级响应。")
                p=d["planProfile"]
                self.assertEqual(p["tier"],expected)
                self.assertEqual(p["cityReference"]["name"],name)
                self.assertRegex(p["cityReference"]["code"],"^\\d{6}$")
                self.assertEqual(d["responseReview"]["decisionCandidates"],["Ⅲ级"])
        for name,expected in [("浙江省杭州市西湖区","县级"),("广州市某区白云镇","乡镇级"),
                              ("某市白云有限责任公司","单位级"),("国网某县供电公司","单位级")]:
            p=preview(name+"停电应急预案","报告。")["planProfile"]
            self.assertEqual(p["tier"],expected)
            self.assertFalse(p["cityReference"])
        d=preview("峨眉山市供水应急预案","预案层级：市级")
        self.assertEqual(d["planProfile"]["tier"],"市级")
        self.assertTrue(any("不一致" in s for s in d["planProfile"]["warnings"]))

    def test_program_ranks_and_extra_water_hazards_do_not_transfer_approval(self):
        d=preview("某市赤潮灾害应急预案","市赤潮灾害应急领导小组启动二级应急工作程序。",
                  "沿海各镇启动相关应急工作程序。","预警分为一级、二级、三级。")
        self.assertIn("赤潮",d["planProfile"]["topics"])
        self.assertEqual(d["responseReview"]["localCandidates"],["Ⅱ级"])
        self.assertFalse(d["responseReview"]["decisionCandidates"])
        self.assertEqual(d["actionReview"]["actions"][0]["stage"],"start")
        self.assertIn("蓝藻水华",preview("某市重点湖泊蓝藻水华防控应急预案","其他。")["planProfile"]["topics"])
        d=preview("政府公报第2期","本预案适用于某省境内发生大面积停电事件应对工作。")
        self.assertEqual(d["planProfile"]["tier"],"省级")
        self.assertIn("电力",d["planProfile"]["topics"])

    def test_workflow_clauses_with_anchors_long_meetings_and_assessments(self):
        d=preview("某学校消防应急预案","接到报警后，应立即核实，确认发生火灾后，立即启动本预案，通知各工作组开展工作。",
                  "组织召开公司大面积停电事件应急领导小组会议。","由属地政府及时组织开展事件处置评估工作。")
        acts=d["actionReview"]["actions"]
        start=next(a for a in acts if a["stage"]=="start")
        self.assertEqual(start['text'],"确认发生火灾后，立即启动本预案")
        self.assertEqual(start['trigger'],"确认发生火灾后")
        self.assertTrue({"meet","review"} <= {a['stage'] for a in acts})

    def test_procedure_continues_across_artificial_span_limit_but_not_physical_pages(self):
        lines=["第一项工作主要由当地主管单位负责处理，","第二项工作应逐条核实并且仔细核对，",
               "应当核准实际管辖和责任单位的身份与作用，","事发地接到消息后在规定时间按程序处",
               "置，协助做好应急资源和应急队伍的调度工作；尽快组织","应急工作组赶赴现场参与应急处置工作。"]
        pages=[("第 1 页",lines,None,[])]
        d=json.loads(run(None,"pdf","预案.pdf",pages=pages))
        annotate(pages,d)
        entry=next(a for a in d["actionReview"]["actions"] if "赶赴现场" in a["text"])
        self.assertIn("尽快组织\n应急工作组",entry["text"])
        self.assertEqual(entry["stage"], "dispatch")

    def test_city_names_containing_lower_tier_words_and_nested_scopes(self):
        import plan_profile as pp
        here=Path(__file__).resolve().parents[1]
        cities=json.loads((here/"assets/city_codes.json").read_text())["codes"]
        self.assertEqual(len(cities),len(set(cities.values())))
        for name,code in cities.items():
            with self.subTest(city=name):
                title=name+"供水突发事件应急预案"
                p=pp.profile([],{"metadata":{"planName":title},"webSource":{"title":title}})
                tier="省级" if code.endswith("0000") else "市级" if code.endswith("00") else "县级"
                self.assertEqual(p["tier"],tier)
                self.assertEqual(p["cityReference"]["name"],name)
        for name,tier in (("江苏省镇江市京口区","县级"),("浙江省桐乡市某街道","乡镇级"),("新乡市某小学","单位级")):
            p=preview(name+"防汛预案","应当报告。")["planProfile"]
            self.assertEqual(p["tier"],tier)
            self.assertFalse(p["cityReference"])

    def test_activation_of_special_program_and_leadership_are_not_decisions(self):
        d=preview("某市生产安全事故应急预案","启动Ⅰ、Ⅱ级应急响应时，市政府按上级统一部署积极配合。",
                  "启动Ⅲ、Ⅳ级应急响应时，市政府迅速成立事故应急救援指挥部。")
        r=d["responseReview"]
        self.assertEqual(r["implementationCandidates"],["Ⅲ级","Ⅳ级"])
        self.assertEqual(r["localCandidates"],["Ⅲ级","Ⅳ级"])
        self.assertFalse(r["decisionCandidates"])
        d=preview("某市供水应急预案","启动一级、二级应急响应，由市政府主要负责同志担任总指挥。",
                  "市政府决定启动三级应急工作程序。","市指挥部建议启动四级应急工作程序。",
                  "市政府不得启动五级应急工作程序。")
        self.assertEqual(d["responseReview"]["localCandidates"],["Ⅰ级","Ⅱ级","Ⅲ级"])
        self.assertFalse(d["responseReview"]["decisionCandidates"])
        self.assertIn("programme", d["responseReview"]["observedForms"])
        self.assertIn("专项工作程序",markdown_review(d))

    def test_conclusion_without_response_and_start_gate(self):
        d=preview("某公司综合应急预案","符合条件时，经应急指挥部批准后，宣布应急终止。",
                  "接到报警后，需确认是否发生火灾，暂不启动本预案。")
        self.assertEqual([a["stage"] for a in d["actionReview"]["actions"]],["end"])

    def test_parallel_governments_and_distinct_starter_survive_after_clause(self):
        s="事发地设区市或县级人民政府分别启动Ⅲ级、Ⅳ级应急响应。"
        r=preview("某省停电应急预案",s,"省政府决定启动一级响应，由市政府组织实施。",
                  "省人民政府启动Ⅱ级应急响应，由省应急指挥部负责指挥应对工作。")["responseReview"]
        self.assertEqual(r["decisionCandidates"],["Ⅰ级"])
        self.assertEqual(r["otherCandidates"],["Ⅰ级","Ⅲ级","Ⅳ级"])
        self.assertEqual(r["implementationCandidates"],["Ⅱ级"])
        self.assertTrue(any(a["kind"]=="启动动作" and a["subject"]=="省人民政府" for a in r["clues"]))
        self.assertEqual([(c["subject"],c["levels"]) for c in r["clues"] if c["kind"]=="分列对应"],
                         [("事发地设区市",["Ⅲ级"]),("县级人民政府",["Ⅳ级"])])
        for sentence in (s.replace("分别",""),s.replace("Ⅲ级、",""),s.replace("分别","建议分别")):
            self.assertFalse(preview("某县停电应急预案",sentence)["responseReview"]["localCandidates"])

    def test_signed_suggestions_are_distinct_from_effective_decisions(self):
        r=preview("某市气象应急预案","经会商，并报请市长签发启动Ⅰ级应急响应。",
                  "由市领导小组组长签发启动Ⅱ级应急响应。","由领导小组组长签发启动Ⅲ级应急响应。",
                  "建议由市长签发启动Ⅳ级应急响应。")["responseReview"]
        self.assertFalse(r["decisionCandidates"])
        self.assertEqual(r["approvalChainCandidates"],["Ⅰ级","Ⅱ级"])
        self.assertTrue(any(c["subject"]=="市长" and c["kind"]=="报批环节" for c in r["clues"]))
        self.assertTrue(any(c["subject"]=="领导小组组长" and c["relation"]=="待核" for c in r["signals"]))

    def test_unique_abbreviation_must_be_bound_in_same_plan_same_city(self):
        first="设立江阴市气象灾害防御领导小组（以下简称“领导小组”），负责协调。"
        last="由领导小组副组长签发启动Ⅱ、Ⅲ级应急响应。"
        d=preview("江阴市气象灾害应急预案",first,last)
        r=d["responseReview"]
        self.assertEqual(r["approvalChainCandidates"],["Ⅱ级","Ⅲ级"])
        self.assertNotIn("Ⅱ级",r["decisionCandidates"])
        hit=next(c for c in r["clues"] if c["kind"]=="签发环节")
        self.assertEqual(hit["subject"],"领导小组副组长")
        self.assertEqual(hit["definition"]["quote"],first)
        self.assertIn("江阴市气象灾害防御领导小组",markdown_review(d))
        other="设立太仓市气象灾害防御领导小组（以下简称“领导小组”）。"
        for lines in ((other,last),(first,other,last),(last,first),(last,)):
            self.assertFalse(preview("江阴市气象灾害应急预案",*lines)["responseReview"]["localCandidates"])

    def test_response_header_requires_immediately_adjacent_explicit_action(self):
        heading="4.2.2 特别重大、重大低温雨雪冰冻灾害应急响应（Ⅰ级、Ⅱ级）"
        activation="发生特别重大、重大冰冻灾害，市指挥部迅速启动本预案，组织协调各地开展工作。"
        r=preview("某市低温雨雪冰冻灾害应急预案",heading,activation)["responseReview"]
        self.assertEqual(r["localCandidates"],["Ⅰ级","Ⅱ级"])
        self.assertFalse(r["decisionCandidates"])
        self.assertEqual(r["clues"][0]["heading"]["quote"],heading)
        self.assertEqual(r["clues"][0]["quote"],activation)
        self.assertEqual(r["clues"][0]["subject"],"市指挥部")
        for lines in ((heading,"联系电话清单",activation),(heading,activation.replace("迅速","建议")),
                      (heading,"收到市指挥部启动本预案的通知后及早处置。"),
                      ("低温雨雪冰冻灾害等级（Ⅰ级）",activation),
                      ("低温雨雪冰冻灾害（Ⅰ级）应急响应",activation),
                      ("二级预警响应",activation),(heading,"市指挥部不能启动本预案。")):
            self.assertFalse(preview("某市冰冻应急预案",*lines)["responseReview"]["localCandidates"])
        pages=[("第 1 页",[heading],None,[]),("第 2 页",[activation],None,[])]
        data=json.loads(run(None,"pdf","预案.pdf",pages=pages))
        annotate(pages,data)
        self.assertFalse(any("heading" in c for c in data["responseReview"]["clues"]+data["responseReview"]["signals"]))

    def test_noisy_cover_may_use_restricted_applicability_without_fabricating_title(self):
        pages=[("第 1 页",["海洋灾害应应","急应应","案","一、总则","本预案适用于自然资源部组织开展的我国管辖海域范围内",
                "风暴潮、海浪、海冰和海啸灾害的调查评估工作。"],None,[])]
        data=json.loads(run(None,"pdf","预案.pdf",pages=pages))
        annotate(pages,data)
        p=data["planProfile"]
        self.assertEqual(p["tier"],"国家级")
        self.assertIn("海洋灾害",p["topics"])
        self.assertFalse(p["title"])
        self.assertEqual(p["evidence"][0]["line"],5)
        d=preview("预案汇编","本预案适用于某省境内发生的雨雪冰冻灾害。")
        self.assertFalse(d["planProfile"]["tier"])
        self.assertFalse(d["planProfile"]["topics"])

    def test_approval_then_start_is_a_decision_only_in_direct_statements(self):
        r=preview("某区台风应急预案","其中Ⅰ级应急响应由区政府批准后启动。",
                  "Ⅱ级应急响应由区防指提出建议后启动。","Ⅲ级应急响应由区政府批准后终止。")["responseReview"]
        self.assertEqual(r["decisionCandidates"],["Ⅰ级"])

    def test_missing_authorization_and_open_decisions_are_not_accepted(self):
        for line in ("未经市政府批准启动Ⅰ级响应。","尚未经市指挥部同意启动一级响应。",
                     "市指挥部研究决定是否启动三级响应。","市政府决定是否启动Ⅲ级响应。",
                     "市防指报告省指挥部批准启动一级响应。","市政府尚未决定启动Ⅰ级响应。",
                     "未经市政府批准，市指挥部决定启动一级响应。"):
            with self.subTest(line=line):
                d=preview("某市防汛应急预案",line)
                self.assertFalse(d["responseReview"]["decisionCandidates"])
                self.assertFalse(any(c["kind"]=="决定或批准" for c in d["responseReview"]["clues"]))
                self.assertFalse(any(a["role"]=="决定或批准" for a in d["actionReview"]["actions"]))
        r=preview("某市应急预案","经省政府批准，市指挥部决定启动一级响应。")["responseReview"]
        self.assertEqual(r["decisionCandidates"],["Ⅰ级"])

    def test_non_local_definition_and_response_headings_are_not_transferred(self):
        d=preview("杭州市气象灾害应急预案","设立杭州市西湖区气象灾害防御领导小组（以下简称领导小组）。",
                  "由领导小组组长签发启动Ⅱ级应急响应。","市级一级预警响应","市政府立即启动本预案。")
        self.assertFalse(d["responseReview"]["localCandidates"])
        self.assertFalse(d["responseReview"]["decisionCandidates"])

    def test_ordered_multi_reports_preserve_each_deadline_and_range(self):
        d=preview("某学校食品安全事故处置预案","第一时间进行口头报告，2小时内再书面报告。",
                  "由学校安全领导小组宣布启动重大安全工作预案，并在5—10分钟内及时报告区应急办。",
                  "接到事故报告后，须在1小时至2小时内向市政府报告。")
        a=d["actionReview"]["actions"]
        reports=[c for c in a if c["stage"]=="report"]
        self.assertEqual([c["timing"].get("literal") for c in reports],["第一时间","2小时内","5—10分钟内","1小时至2小时内"])
        for act in reports[-2:]:
            self.assertNotIn("value",act["timing"])
            self.assertTrue(act["timing"]["reviewRequired"])
        start=next(c for c in a if c["stage"]=="start")
        self.assertEqual(start["owner"],"学校安全领导小组")
        self.assertNotIn("报告",start["text"])
        for clause in ("城市管理工作预案应当及时修订。","按照工作预案，做好保障工作。"):
            self.assertFalse(preview("某区防汛预案",clause)["actionReview"]["actions"])

    def test_traffic_management_and_situational_assessment(self):
        d=preview("某市人事考试突发事件应急预案","市应急领导小组对事态发展进行预测分析，提出处理意见。",
                  "值班领导接到报告后，应迅速派员赶往阻塞地进行疏导。")
        self.assertIn("考试",d["planProfile"]["topics"])
        self.assertEqual([c['stage'] for c in d["actionReview"]["actions"]],["meet","dispatch"])
        self.assertIn("测绘保障",preview("测绘应急保障预案","配合。")["planProfile"]["topics"])

    def test_jurisdiction_in_named_department_and_drafting_agency(self):
        d=preview("Document","本预案适用于高平市交通运输局预防及应对处置高平市行政管辖范围内因自然灾害造成的公路交通事件。",
                  "高平市交通运输局成立高平市公路交通突发事件应急指挥部（以下简称局指挥部），统一指挥。",
                  "局指挥部的应急响应由高到低设定为Ⅰ级、Ⅱ级。")
        self.assertFalse(d["planProfile"]["title"])
        self.assertEqual(d["planProfile"]["tier"],"县级")
        self.assertEqual(d["planProfile"]["cityReference"]["name"],"高平市")
        self.assertEqual(d["responseReview"]["localCandidates"],["Ⅰ级","Ⅱ级"])
        self.assertIn("definition",d["responseReview"]["clues"][0])
        self.assertFalse(d["responseReview"]["decisionCandidates"])
        d=preview("湖南测绘应急保障预案","本省测绘应急响应分为二个等级。","本预案由湖南省国土资源厅制定并根据实际工作需要更新。")
        self.assertEqual(d["planProfile"]["tier"],"省级")
        self.assertFalse(d["responseReview"]["localCandidates"])
        d=preview("测绘应急保障预案","上位预案由湖南省国土资源厅制定。")
        self.assertFalse(d["planProfile"]["tier"])
        for org in ("高平市某区教育局","高平市第一实验小学","高平市热力公司"):
            d=preview("Document","本预案适用于"+org+"发生的火灾。")
            self.assertFalse(d["planProfile"]["cityReference"])

    def test_office_needs_local_evidence_and_signature_qualification(self):
        d=preview("青山路办事处防汛应急预案","本预案适用于青山路办事处辖区内洪涝灾害。",
                  "党工委、办事处设立青山路办事处防汛抗旱指挥部（以下简称“青防指”），统一领导。",
                  "Ⅳ级应急响应由青防指副指挥长（当日办事处值班的班子成员）签发启动，Ⅱ级响应由青防指指挥长签发启动。")
        r=d["responseReview"]
        self.assertEqual(d["planProfile"]["tier"],"乡镇级")
        self.assertEqual(r["approvalChainCandidates"],["Ⅱ级","Ⅳ级"])
        self.assertFalse(r["decisionCandidates"])
        self.assertTrue(any("当日" in c["subject"] and "definition" in c for c in r["clues"]))
        for name in ("某公司驻外办事处","某地驻外办事处"):
            self.assertNotEqual(preview(name+"防汛预案","处置。")["planProfile"]["tier"],"乡镇级")

    def test_distinct_signer_after_response_never_absorbs_verb(self):
        d=preview("某市海洋灾害预案","研判后，确定启动I级应急响应，由市指挥部总指挥签发启动命令。",
                  "确定启动Ⅱ级应急响应，由市指挥部副总指挥签发Ⅱ级应急响应启动命令。",
                  "由区海洋灾害应急指挥机构负责人签发Ⅳ级应急响应启动命令。",
                  "由市海洋局局长签发Ⅲ级预警信息。")
        r=d["responseReview"]
        self.assertEqual(r["approvalChainCandidates"],["Ⅰ级","Ⅱ级"])
        self.assertEqual(r["otherCandidates"],["Ⅳ级"])
        self.assertFalse(r["decisionCandidates"])
        self.assertFalse(any("签发" in c["subject"] or "响应" in c["subject"] for c in r["clues"]))
        d=preview("某市大面积停电应急预案","联席会议第一召集人报请市人民政府决定启动I级、II级应急响应。",
                  "市防指未报请市政府批准启动Ⅲ级应急响应。")
        self.assertEqual(d["responseReview"]["approvalChainCandidates"],["Ⅰ级","Ⅱ级"])
        self.assertFalse(d["responseReview"]["decisionCandidates"])

    def test_pdf_signature_cannot_be_severed_at_the_fifth_line(self):
        lines=["商都路办事处防汛应急预案","本预案适用于商都路办事处辖区内洪涝灾害。",
               "办事处设立商都路办事处防汛抗旱指挥部（以下简称“商防指”）。",
               "汛期值班期间各单位要按照职责安排工作并认真落实各",
               "项保障工作，各部门根据职责做好应急保障，防汛办密切关注预警",
               "提醒和上级指令，统筹考虑影响程度和防御能力等，综合会商研判并",
               "启动应急响应，并通报各单位做好抢险准备。Ⅳ级应急响应由",
               "商防指副指挥长签发启动，Ⅲ级应急响应由商防指常务副指",
               "挥长签发启动，Ⅱ级应急响应由商防指指挥长签发启动。"]
        pages=[("第 1 页",lines,None,[])]
        d=json.loads(run(None,"pdf","预案.pdf",pages=pages))
        annotate(pages,d)
        self.assertEqual(d["responseReview"]["approvalChainCandidates"],["Ⅱ级","Ⅲ级","Ⅳ级"])
        self.assertFalse(d["responseReview"]["decisionCandidates"])

    def test_termination_chain_and_intermediate_consent_are_not_activation(self):
        for verb in ("结束","终止","解除","中止"):
            d=preview("某省地质灾害应急预案","一级响应经省地灾防指指挥长同意，报请省防灾减灾救灾委员会批准后"+verb+"。")
            r=d["responseReview"]
            self.assertFalse(r["localCandidates"])
            self.assertTrue(any(c["kind"]=="终止线索" for c in r["signals"]))
        d=preview("某省地灾预案","一级响应经省防指同意，报请省政府批准后启动。")
        self.assertNotIn("省防指",[c["subject"] for c in d["responseReview"]["clues"] if c["kind"]=="决定或批准"])
        self.assertIn("省政府",[c["subject"] for c in d["responseReview"]["clues"] if c["kind"]=="报批环节"])

    def test_complementary_bounds_are_one_literal_when_explicitly_linked(self):
        d=preview("某市防汛预案","直接造成死亡3人以上10人以下，或重伤10人以上、50人以下。",
                  "水平能见度≥1千米且＜10千米。","两日累计雨量达到80～120毫米（不含），或总损失5000万元以上、1亿元以下。",
                  "影响人口5万人以上，10万人以下。","水位≥2米且流量＜5立方米/秒。","降雨量5毫米以上或10毫米以下。")
        self.assertEqual([v["literal"] for v in d["indicatorReview"]],
                         ["3人以上10人以下","10人以上、50人以下","≥1千米且＜10千米","达到80～120毫米（不含）",
                         "5000万元以上、1亿元以下","5万人以上，10万人以下","≥2米","＜5立方米/秒","5毫米以上","10毫米以下"])

    def test_trigger_keeps_branches_and_nearest_explicit_precondition(self):
        d=preview("某县地震预案","当省内发生M<3.0级地震，或我市发生M<2.5级地震，产生明显震感，启动有感响应。",
              "事发地县政府在接到事故报告后，立即组织人员转移，达到本级应急响应启动条件的，立即启动应急响应。",
              "省指挥部启动Ⅲ级应急响应，并对我市通信保障提出要求的。",
              "按照县级响应相关规定，及时向县委报告火情。","按照分级响应原则，由县政府对本地区出现的粮食应急状态做出启动应急响应的决定。")
        acts=d["actionReview"]["actions"]
        starts=[c for c in acts if c["stage"]=="start"]
        self.assertEqual(len(starts),3)
        self.assertEqual(starts[0]["trigger"],"当省内发生M<3.0级地震，或我市发生M<2.5级地震，产生明显震感")
        self.assertEqual(starts[1]["trigger"],"达到本级应急响应启动条件的")
        self.assertEqual(starts[1]["timing"]["anchor"],starts[1]["trigger"])
        self.assertEqual(starts[2]["trigger"],"本地区出现的粮食应急状态")
        self.assertFalse(next(a for a in acts if a["stage"]=="report")["trigger"])

    def test_direct_action_beats_condition_purpose_and_planning(self):
        d=preview("某市旅游应急预案","县财政局及时下拨救灾资金和物资，用于支持做好自然灾害救助工作。",
                  "建立健全应急状态下集中生产调度和紧急采购供应机制，提升救灾物资保障的社会协同能力。",
                  "当游客得到妥善救治、事件得到有效控制后，市旅游应急委宣布应急结束。",
                  "当出现下列条件时，市指挥部可视情宣布应急响应终止。",
                  "市文旅局接到报告后，要立即上报市政府，市旅游指挥中心可根据实际情况组织工作组开展事件善后处置。")
        acts=d["actionReview"]["actions"]
        moves=[a for a in acts if a["stage"]=="dispatch"]
        self.assertEqual(len(moves),1)
        self.assertIn("下拨",moves[0]["text"])
        ends=[a for a in acts if a["stage"]=="end"]
        self.assertEqual(len(ends),2)
        self.assertEqual(ends[1]["role"],"视情终止")
        self.assertFalse(next(a for a in acts if a["stage"]=="review")["trigger"])

    def test_qualified_institution_and_explicit_mandate_keep_original_names(self):
        d=preview("某县地震预案","由指挥部办公室（县应急管理局）启动三级响应，并报告。",
                  "以县指挥部办公室名义启动二级应急响应。","不得以县指挥部办公室名义启动一级响应。",
                  "分析研判灾害影响程度和范围。")
        r=d["responseReview"]
        self.assertEqual(r["localCandidates"],["Ⅱ级","Ⅲ级"])
        self.assertFalse(r["decisionCandidates"])
        self.assertIn("指挥部办公室(县应急管理局)",[c["subject"] for c in r["clues"]])
        self.assertIn("meet",[a["stage"] for a in d["actionReview"]["actions"]])

    def test_spaced_response_split_within_topic_and_column_guard(self):
        pages=[("第 2 页",["根据自然灾害程度等因素，省级自","","然灾害救助应急响应分为一级、二级、三级、四级。",
               "负责组织落实辖区的风险工作、宣   根据响应等级开展工作部署、会商研判、决定启动响 负责辖区核灾报灾。"],None,[])]
        data=json.loads(run(None,"pdf","某省救助预案.pdf",pages=pages))
        data["metadata"]["planName"]="某省救助预案"
        pages[0][1].insert(0,"某省救助预案")
        annotate(pages,data)
        self.assertEqual(data["responseReview"]["localCandidates"],["Ⅰ级","Ⅱ级","Ⅲ级","Ⅳ级"])
        self.assertFalse(data["actionReview"]["actions"])

    def test_conditions_and_stock_requirements_do_not_issue_commands(self):
        d=preview("某县旅游预案","当旅游者得到妥善安排和救治、旅游突发事件得到有效控制后，县旅游应急委宣布应急结束。",
                  "灾害损失达到市级启动响应条件的，及时向市政府报告。","各部门应储备能够满足本区域启动二级响应需要的物资。")
        a=d["actionReview"]["actions"]
        self.assertEqual([c["stage"] for c in a],["end","report"])
        self.assertIn("得到妥善安排和救治",a[0]["trigger"])
        self.assertFalse(d["responseReview"]["decisionCandidates"])
