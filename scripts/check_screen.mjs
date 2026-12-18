// Run the project's actual stage classifier against one read-only preview.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import assert from "node:assert/strict";

const [modulePath, previewPath] = process.argv.slice(2);
if (!modulePath) throw new Error("用法：node check_screen.mjs managedPlanInformation.js [预览.json]，默认读标准输入");
const { workflowStages, planGuide } = await import(pathToFileURL(resolve(modulePath)).href);
const p = JSON.parse(readFileSync(previewPath || 0, "utf8"));
assert.equal(p.preview_only, true);
if (p.planView) {
  assert.equal(p.planView.readOnly, true);
  assert.equal(p.planView.schemaVersion, 1);
  assert.ok(!p.skillPackage && !p.dispatchSupplement);
  assert.deepEqual(p.fieldAudit.missing, {}, "请先按字段清单补齐缺项");
  const stages = ["report", "meet", "start", "dispatch", "end", "review"];
  const levels = p.planView.levels.length ? p.planView.levels : [{ name: "", level: null }];
  const all = [...p.workflowNodes, ...p.planView.groups, ...p.planView.memberDuties];
  const branches = new Set(["", ...all.map(n => n.branch).filter(Boolean)]);
  const seen = new Set();
  let checks = 0;
  for (const { level, name } of levels) for (const branch of branches) {
    for (const phase of ["", "before_response", "active_response", "recovery"]) {
      const rows = planGuide(p, name, { branch, phase });
      const applies = item => (!item.branch || item.branch === branch) && item.scope.some(w =>
        (!w.levels || w.levels.includes(level)) && (!phase || !w.phase || w.phase === "any_time" || w.phase === phase));
      const expected = p.workflowNodes.filter(applies);
      for (const key of [...stages, "groups", "memberDuties"]) {
        const flow = stages.includes(key);
        const records = rows.find(r => r.key === key)?.items || [];
        const ids = flow ? expected.filter(n => n.stage === key).map(n => "step-" + n.id) :
          p.planView[key].filter(applies).map(n => key + "-" + n.id);
        assert.deepEqual(records.map(r => r.id).sort(), ids.sort(), [name, phase, branch, key].join("/"));
        for (const r of records) {
          assert.equal(r.dispatchAllowed, false);
          assert.ok(r.sources.length, r.id + " 无原文引文");
          if (flow) seen.add(r.id.slice(5));
        }
      }
      checks++;
    }
  }
  assert.deepEqual([...seen].sort(), p.workflowNodes.map(n => n.id).sort(), "有节点从未展示");
  console.log(JSON.stringify({ checks, nodes: seen.size, levels: levels.map(l => l.name), branches: [...branches] }));
  process.exit(0);
}
assert.ok(!p.workflowNodes, "自动稿请先按 fieldAudit 核对，再编译完整审阅包");
const groups = workflowStages(p.items, p.level);
const actual = groups.flatMap(g => g.items.map(item => {
  assert.equal(item.stage, g.key, item.id + " 所在阶段错误");
  assert.ok(item.topic !== "workflow" && !(item.topic === "dispatch" && item.label === "力量内容"),
    item.id + " 可能进入拟单");
  return item.id;
}));
assert.deepEqual(actual.sort(), p.items.map(i => i.id).sort(), "条目被过滤、合并或重复");
assert.deepEqual(groups.map(g => g.key), ["report", "meet", "start", "dispatch", "end", "review"]);
console.log(JSON.stringify({level: p.level, counts: Object.fromEntries(groups.map(g => [g.key, g.items.length])),
  empty: groups.filter(g => !g.items.length).map(g => g.name), pending: p.pending.length,
  review: p.items.filter(i => i.review).length, excluded: p.excluded.length}));
assert.ok(!p.pending.length && actual.length, "存在缺字段节点或没有适用条款，需回查原件与范围");
