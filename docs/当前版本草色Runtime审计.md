# 当前版本草色 Runtime 审计

## 结论

公开版的 `grass` 评分事实现在直接使用当前游戏 Grass 调色板写入结果，并按探针现行语义分类。它不使用最终调色板槽位 0，也不根据显示 RGB 猜测颜色。

字段关系：

```text
Grass writer 输出索引[0]
  -> grass_source_index
  -> subtype 对应的探针索引分类表
  -> is_green_grass / is_white_grass / is_pink_grass
  -> legacy_grass_flags
  -> flags.grass
```

`flags.grass` 在绿草、白草、粉草任一分类命中时为真。只有 Lush（`biome == 0`）且原生 Grass 捕获完整时，该事实才被标记为已知；其他生态或捕获缺失继续保持 unknown。

## 原生来源

- Grass writer 调用后捕获：`VA 0x140628DE2 / RVA 0x628DE2`
- GrassAlt writer 调用后捕获：`VA 0x140628E22 / RVA 0x628E22`
- Grass 调用点把输出颜色地址和索引地址传入原生 writer，其中索引位于 `GcPlanetColourData +0x50`。
- 当前探针 `hook7_1.py` 的 `Palettes_Grass_idx` 同样读取 `GcPlanetColourData +0x50`。

因此，Runtime 的 `grass_colour_indices[0]` 与探针的 `Palettes_Grass_idx` 是同一原生字段。后续生成阶段会覆盖最终 palette slot 0；该槽位当前表示 Leaf，不能作为 Grass 的替代来源。

## 当前 Runtime 验证

坐标 `1092FC199985` 连续采集稳定。Lush slot 1 的结果为：

```text
biome = 0
biome_subtype = 3
grass_colour_indices = [0, 7, 9, 6, 5]
```

探针对 subtype 3 的规则将源索引 0 分类为绿草，因此：

```text
is_green_grass = true
is_white_grass = false
is_pink_grass = false
legacy_grass_flags = 1
flags.grass = true
```

当前 Runtime 的第二个 Grass 索引为 `9`；旧参考中的 `8` 已过时，不参与当前版本判定。

证据优先级：Runtime Evidence > Probe Result > Static RE > 第三方假设 > 旧参考。
