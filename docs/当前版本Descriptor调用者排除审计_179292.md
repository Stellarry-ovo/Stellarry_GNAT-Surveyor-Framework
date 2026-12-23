# 当前版本 Descriptor 调用者排除审计（179292）

## 结论

`sub_140448BD0` 是通用 Descriptor 选择包装器，不等于星球生物生成器。当前三个静态调用者均不能仅凭资源路径直接证明动物属于当前星球。

| 调用位置 | 静态所有者/用途 | 证据状态 |
|---|---|---|
| `RVA 0x61ABAC` | `cGcWonderManager` 的奇观/目录展示记录 | 已排除，不作为星球 Runtime 生物证据 |
| `RVA 0xFA7EEA` | 奇观星球展示构建路径，引用 `WONDERPLANET.SCENE.MBIN` | 已排除，不作为星球 Runtime 生物证据 |
| `RVA 0x1D6BA7` | 通用实体/模型装载路径 | 仅为候选，需要独立的 Planet Seed 或星球上下文连接 |

## Runtime 证据

修复 Hook 指令边界后，存档载入稳定捕获到 `RVA 0x61ABAC` 的 20 组选择记录，包括普通动物、怪异动物和植被资源。记录具有各自的选择种子，但没有 Planet Seed 或当前星球上下文。

示例：

```text
caller_rva=0x61ABAC
resource=MODELS/PLANETS/CREATURES/GRUNTRIG/GRUNT.SCENE.MBIN
seed=0xFF54BE7A2E443F95
```

## Static RE 证据

`sub_14061AA00` 的输入是 `cGcWonderManager` 管理的 `0xAC0` 字节记录。Descriptor 选择器位于记录 `+0x70`，资源键位于 `+0xC0`，选择种子位于 `+0x528/+0x548`。上层 `sub_140621D00` 从 Wonder Manager 的请求列表取出记录并按类型分发。

因此，该分支捕获到动物资源只说明奇观目录正在构建展示模型，不能说明动物会在玩家当前星球生成。

## First Divergence

此前错误发生在“通用 Descriptor 包装器调用”被解释为“当前星球动态动物实例”这一语义绑定步骤，而不是 Descriptor 解析本身。现已在诊断日志中标记并排除两个奇观展示调用者。

后续只有满足以下至少一项的路径才能进入星球生物 Runtime Truth：

1. 同一请求对象直接持有并匹配自然生成的 Planet Seed；
2. 同一线程和调用栈存在已验证的 Planet Context 所有者；
3. 实例提交函数能连接到当前星球的 Creature Generation 数据；
4. Live Probe 和 Runtime 实例在同一坐标、同一星球上形成可复现配对。

## 当前版本真实普通动物实例链

当前 `179292` 可执行文件已静态闭合以下路径：

```text
GcCreatureRoleData
  -- sub_1416921C0 / RVA 0x16921C0 -->
GcCreatureSpawnData
  -- sub_1402130D0 / RVA 0x2130D0 -->
CreatureFilenameTable（表项步长 0x30）
  --> cGcEcosystem::SpawnIndividual
      sub_14123ECF0 / RVA 0x123ECF0
```

`RVA 0x16921C0` 的当前反编译直接显示：

- 从 `GcCreatureRoleData +0x5A0` 复制 16 字节候选 ID；
- 从 `+0x5B0/+0x5B8` 消费种子及有效标志；
- 将候选 ID 写入 `GcCreatureSpawnData +0xF8`；
- 同时复制饮食、生态密度、活动区域、地形类型等生成字段。

`RVA 0x2130D0` 使用 16 字节 Creature ID 查询 `cGcEcosystem +0x44330`
持有的 FilenameTable，命中后返回 `0x30` 字节表项。`RVA 0x123ECF0`
由当前程序内的函数断言字符串直接标识为
`cGcEcosystem::SpawnIndividual`，第八个 ABI 参数仍为 `TkID<128> const&`。

诊断桥已增加三者的事务式窄 Hook：全部签名必须唯一、入口字节必须精确匹配，
否则整组拒绝安装。生产构建不启用该组 Hook。

## 2026-09-19 实例连接与稳定性验证

第一次实现曾直接 Hook 全局 `RVA 0x2130D0`。存档载入阶段捕获了 976 次来自
`caller_rva=0x16901F4` 的资源表初始化/枚举调用，并同步写入日志约 40 秒，随后
游戏退出。该批调用不是当前星球动物实例，不能进入 Runtime Truth。

修复版不再改写全局 FilenameTable 查询入口。现在只改写
`cGcEcosystem::SpawnAsync` 内唯一的查询指令：

```text
SpawnAsync host       RVA 0x123BEF0
Filename lookup call  RVA 0x123BF12
原始目标              RVA 0x2130D0
```

修复版载入同一存档成功，游戏进程保持响应，桥日志无错误。FilenameTable 的全部
29 条新记录均来自 `caller_rva=0x123BF12`，未再出现 `0x16901F4` 初始化日志风暴。

同一次载入已经以相同的 16 字节 Creature ID 闭合资源查询与实例提交。例如：

```text
Creature ID  0x4E4147454C4F5754:000045504F4C4554
Filename     MODELS/PLANETS/CREATURES/ANTELOPERIG/ANTELOPETWOLEGS.SCENE.MBIN
Spawn type   25
Spawn role   3
Spawn result returned=1
```

另一个已闭合实例为：

```text
Creature ID  0x0000544E45444F52:0000000000000000
Filename     MODELS/PLANETS/CREATURES/RODENTRIG/RODENT.SCENE.MBIN
Spawn type   26
Spawn role   4
Spawn result returned=1
```

`RoleData -> SpawnData` 同时捕获到 479 条记录，来源固定为
`caller_rva=0x16920B4`，并逐条确认源 ID 与 `SpawnData +0xF8` 目标 ID 相等。
因此当前版本的普通动物实例链已经获得 Runtime 证据，不再依赖通用 Descriptor
包装器或奇观展示路径。诊断日志仍只用于审计；正式结果必须按 Planet Context、
Creature ID 和实例提交状态聚合，不能把资源表初始化记录写入星球数据。

修复版随后连续执行 20 次只读原生星系预览，共生成 96 颗星球。两轮相同坐标
返回的星球数量一致，游戏进程持续响应，桥日志错误数为 0，且仍未出现
`caller_rva=0x16901F4`。压力检查期间实际落地星球的 Filename 查询与实例提交
计数保持相差 1（异步查询允许存在尚未提交的末尾请求），没有重现载入崩溃。
